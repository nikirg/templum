# Development Guide

## What this project is

An api on the `templum` runtime. All logic is in **services**; each service has a folder of its own with everything about it. The runtime starts and stops them, injects them into routers and gives contracts for storage; the project writes ordinary Python and SQL.

```text
router.py   → service.py                      HTTP
service.py  → _repository.py, _queue.py, ...  private parts
service.py  → another service                 through its public methods only
```

All rules below are **required** unless marked as a default.

---

## Project Structure

```text
app/
├── setup.py          creates and registers everything
├── api.py            FastAPI options and the list of routers
├── config.py         settings
├── cli/main.py       commands
├── clients/<name>/   clients of outside systems used by several services
└── services/<name>/
    ├── schemas.py        models the service takes and returns
    ├── exceptions.py     errors of the service
    ├── service.py        logic
    ├── router.py         HTTP
    ├── access.py         rights
    ├── _repository.py    SQL
    ├── _queue.py         queue
    └── _<part>.py        any other private part
migrations/           changes of the database schema
tests/
```

* A service has only the files it needs.
* A module with a leading underscore is private: only its own folder imports it.
* `app/api.py`, `app/setup.py`, `app/config.py`, `app/services/`, `app/clients/`, `migrations/` and `tests/` are the feature zone. CI flags a change outside it for an engineer to review.

---

## Services

```python
class DocumentService(BaseDependency):
    def __init__(self, pool: PostgresPool) -> None:
        self._pool = pool
        self._repository = DocumentRepository(pool)
        self._queue = WordCountQueue(pool)
        self._counting = BackgroundLoop(self._count_next)

    async def init(self) -> None:
        await self._counting.init()

    async def dispose(self) -> None:
        await self._counting.dispose()

    async def get(self, document_id: UUID) -> Document:
        document = await self._repository.get(document_id)
        if document is None:
            raise DocumentNotFound(f"no document {document_id}")
        return document

    async def list_by_user(self, user_id: UUID) -> list[Document]:
        return await self._repository.list_by_user(user_id)

    async def create(self, data: DocumentCreate, user_id: UUID) -> Document:
        document = Document(title=data.title, text=data.text, created_by=user_id)
        async with self._pool.transaction():
            await self._repository.create(document)
            await self._queue.push(CountWords(document_id=document.id))
        return document

    async def delete(self, document_id: UUID) -> None:
        await self._repository.delete(document_id)

    async def _count_next(self) -> None:
        message = await self._queue.pop()
        if message is None:
            await asyncio.sleep(1)
            return
        document = await self._repository.get(message.body.document_id)
        if document is not None:
            word_count = len(document.text.split())
            await self._repository.set_word_count(document.id, word_count)
        await self._queue.ack(message)
```

* A service is what does a business task. Pools, clients, repositories and queues are not services and are not named so.
* It inherits `BaseDependency`. Do not call `super().__init__()`: there is nothing to call.
* `__init__` takes resources (a pool, a client) and other services. It never reads the config, opens a connection or creates another public service.
* It creates its own private parts from what it was given. Who creates a part with `init` and `dispose` also calls them.
* `__init__` starts nothing. What must be started and stopped goes to `init` and `dispose`.
* A service knows nothing about HTTP and rights: no `HTTPException`, no `Request`. It raises errors from its `exceptions.py`.
* A part needed by a second service becomes a service of its own, in its own folder.
* Split a big service by the data its methods work with. A private part never takes its parent.

---

## Setup

```python
class AppSetup(DependencySetup):
    """Creates everything the app is made of, then registers it."""

    def __init__(self, config: Config) -> None:
        pool = PostgresPool(config.POSTGRES)
        token_verifier = StaticTokenVerifier(
            config.APP_AUTH_TOKEN, TokenClaims(user_id=config.APP_USER_ID)
        )
        document_service = DocumentService(pool)
        health_checks = HealthChecks([PostgresHealthCheck(pool)])

        self.register(pool)
        self.register(token_verifier, as_type=BaseTokenVerifier)
        self.register(document_service)
        self.register(health_checks)
```

* The only place where services and resources are created.
* First create each as a local variable, then register each. `register` returns nothing. Keep nothing on `self`.
* Register in the order of creation: `init` goes in this order, `dispose` in the reverse one.
* `as_type` registers an implementation under its contract.
* `SchedulerService` is registered last.

---

## Storage

```python
class DocumentRepository(PostgresRepository[Document]):
    table = "documents"

    async def list_by_user(self, user_id: UUID) -> list[Document]:
        return await self._fetch(
            "SELECT * FROM documents WHERE created_by = $1 ORDER BY title", user_id
        )

    async def set_word_count(self, id: UUID, word_count: int) -> None:
        await self._execute(
            "UPDATE documents SET word_count = $2 WHERE id = $1", id, word_count
        )
```

* CRUD is inherited from `PostgresRepository[Model]`; the model has a field `id`, its fields are the columns. Nested models and dicts are `jsonb`.
* Any other query is a method with its own SQL and a name that says what it returns. No generic filters.
* Values go into SQL only as `$1`, `$2`, never by formatting strings.
* `update` writes the whole row. To change one field, write a method: `set_status(id, status)`.
* A join returns a model of its own through `_fetch_as(Model, sql)`. The method lives in the repository whose items it lists. Reading another service's table in a join is allowed, writing to it is not.
* Writes that belong together go in `async with self._pool.transaction():`. Inside it, no `asyncio.gather`: a transaction has one connection.
* Tables are changed only by files in `migrations/`. The app never changes the schema itself.
* Redis: `RedisKeyValueStore[Model]` with a `prefix`; a class over `RedisClient` for anything else. Files: `BaseObjectStorage`.

---

## Background work

* Background work is a `BackgroundLoop` of the service. Never use `asyncio.create_task` for it: such a task dies silently on its first error.
* The function sleeps when there is nothing to do.
* Work that must not be lost goes through a queue, a private `BaseQueue` of the service: `push` in the transaction with the data, `ack` after the work. How long `pop` hides a message must be longer than the work takes.
* A message may come twice: processing it again must do no harm.
* IO only. A computation of more than a few milliseconds goes to `asyncio.to_thread` or a separate process.
* Every process runs its own loops. What only one may do at a time takes a lock (`BaseLocks`).
* Work on a schedule is a `BaseScheduledTask` given to `SchedulerService`: it calls a service and holds no logic itself. Long work it pushes to a queue.

---

## Routers

```python
document_router = APIRouter(prefix="/documents", tags=["documents"])


@document_router.post("", status_code=status.HTTP_201_CREATED)
async def create_document(
    body: DocumentCreate, user: CurrentUser, documents: Documents
) -> Document:
    return await documents.create(body, user.user_id)


@document_router.get("")
async def list_documents(user: CurrentUser, documents: Documents) -> list[Document]:
    return await documents.list_by_user(user.user_id)


@document_router.get("/{document_id}")
async def get_document(document: OwnDocument) -> Document:
    return document


@document_router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(document: OwnDocument, documents: Documents) -> None:
    await documents.delete(document.id)
```

* A router is the module's `APIRouter`, listed in `app/api.py`.
* A route takes who is calling and what it needs through `Depends`, calls a service and returns its model. No logic.
* Every error of the service a caller can cause becomes an `HTTPException` here or in `access.py`.
* Default: a list that can grow without limit is paged.

---

## Authentication and rights

`app/services/user/authentication.py` says **who** is calling:

```python
class TokenClaims(BaseModel):
    user_id: UUID


CurrentUser = Annotated[TokenClaims, Depends(BaseTokenVerifier.authenticate)]
```

The setup registers the verifier: `self.register(token_verifier, as_type=BaseTokenVerifier)`. Use `JwtVerifier`, `UserTokenVerifier` or `StaticTokenVerifier`, or inherit `BaseTokenVerifier` and write `verify`.

`access.py` of a service says **what** they may do:

```python
Documents = Annotated[
    DocumentService, Depends(DependencyInjector.provide(DocumentService))
]


async def own_document(
    document_id: UUID, user: CurrentUser, documents: Documents
) -> Document:
    """The document of the path; 404 for a missing one and for another user's."""
    not_found = HTTPException(status.HTTP_404_NOT_FOUND, "no such document")
    try:
        document = await documents.get(document_id)
    except DocumentNotFound as error:
        raise not_found from error
    if document.created_by != user.user_id:
        raise not_found
    return document


OwnDocument = Annotated[Document, Depends(own_document)]
```

* Rights are always checked in the router layer, by a dependency that returns the item: a route gets `OwnDocument`, not a `document_id`.
* Every route takes `CurrentUser` or a dependency from `access.py`, unless it is meant to be public.
* An item the caller may not see is a 404, an action they may not do is a 403.
* Lists are filtered in SQL, by an argument the router passes, never after the query.
* Code that calls services on behalf of a user without a router (an agent, a bot) passes what the user may see as a required argument.

---

## Configuration

* Settings are fields of `Config`; nothing else reads the env.
* Groups are nested models: `POSTGRES: PostgresConfig = PostgresConfig()` is read from `POSTGRES__DSN`.
* Secrets are `SecretStr`. A setting that must be given has no default: `APP_AUTH_TOKEN: SecretStr = Field(default=...)`.

---

## Outside systems

* A client used by one service is its private part, `_<name>.py`; used by several, `app/clients/<name>/`.
* It holds a connection → it inherits `BaseDependency`, is created in the setup and registered.
* Set a timeout on every request.

---

## Testing

* Repositories, queues and services over them are tested on a real Postgres: it is their SQL that has to be right. Every query returning a model has a test.
* Outside systems are replaced by fakes passed to `__init__`.
* Every route with rights has a test that another user is refused.
* Loops are tested by what they do in the end, not by calling private methods.

---

## Adding a service

1. `app/services/<name>/`: `schemas.py`, `exceptions.py`, `service.py`, and `_repository.py` with a migration if it stores data.
2. `router.py` and `access.py`.
3. Create and register it in `app/setup.py`; add the router in `app/api.py`.
4. Tests.

---

## Logging

Use the standard `logging`: `logger = logging.getLogger(__name__)`.

---

## Running

```bash
uv run {{ project_name }} serve uvicorn --reload
```
