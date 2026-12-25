# Templum

[![PyPI version](https://img.shields.io/pypi/v/templum)](https://pypi.org/project/templum/)
[![PyPI downloads](https://img.shields.io/pypi/dm/templum)](https://pypi.org/project/templum/)

Templum generates a FastAPI project and gives it a small runtime: a setup that creates and starts everything, contracts for storage and queues, background loops, authentication. The rest is ordinary Python: services, SQL and routers.

```text
router.py      HTTP: who is calling, what they may do, errors into statuses
    │
service.py     business logic, background work
    │
_repository.py, _queue.py     private: SQL, Redis, S3
```

Every service is a folder with everything about it. A generated project ships a `CLAUDE.md` with the rules, so that an AI agent writes the code in the same shape an engineer reviews.

## Quick start

```bash
uvx templum web shop
cd shop
uv run shop serve uvicorn --reload
```

The api is on `http://localhost:8000`, its docs on `/docs`. The project starts empty, with only `/health/live` and `/health/ready`.

## A service, step by step

Documents of users; the words of each are counted in the background. It needs Postgres: `uv add 'templum[postgres]'`.

```text
app/services/document/
├── schemas.py        models
├── exceptions.py     errors of the service
├── service.py        logic
├── router.py         HTTP
├── access.py         rights
├── _repository.py    SQL
└── _queue.py         the queue of the background work
```

### 1. The models

```python
class DocumentCreate(BaseModel):
    title: str
    text: str


class Document(BaseModel):
    id: UUID = Field(default_factory=uuid4)
    title: str
    text: str
    created_by: UUID
    word_count: int | None = None


class CountWords(BaseModel):
    """A message of the queue."""

    document_id: UUID
```

### 2. The repository

`get`, `get_many`, `get_page`, `create`, `update` and `delete` are inherited: a field of the model is a column of the table. Anything else is a method with its SQL.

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

The table is created by a migration, with whatever tool the project uses:

```sql
CREATE TABLE documents (
    id uuid PRIMARY KEY,
    title text NOT NULL,
    text text NOT NULL,
    created_by uuid NOT NULL,
    word_count integer
);
CREATE INDEX ON documents (created_by);

CREATE TABLE word_count_queue (
    id uuid PRIMARY KEY,
    body jsonb NOT NULL,
    visible_at timestamptz NOT NULL
);
```

### 3. The queue

Templum gives only the contract, `push`, `pop` and `ack`. How messages are kept, hidden and retried is the engineer's decision:

```python
class WordCountQueue(BaseQueue[CountWords]):
    """A popped message is hidden for five minutes: without an ``ack`` it
    comes again."""

    def __init__(self, pool: PostgresPool) -> None:
        self._pool = pool

    async def push(self, body: CountWords) -> None:
        async with self._pool.connection() as connection:
            await connection.execute(
                "INSERT INTO word_count_queue VALUES ($1, $2, now())", uuid4(), body
            )

    async def pop(self) -> Message[CountWords] | None:
        async with self._pool.connection() as connection:
            row = await connection.fetchrow("""
                UPDATE word_count_queue SET visible_at = now() + interval '5 minutes'
                WHERE id = (
                    SELECT id FROM word_count_queue WHERE visible_at <= now()
                    ORDER BY visible_at LIMIT 1 FOR UPDATE SKIP LOCKED
                )
                RETURNING id, body
            """)
        return Message[CountWords].model_validate(dict(row)) if row else None

    async def ack(self, message: Message[CountWords]) -> None:
        async with self._pool.connection() as connection:
            await connection.execute(
                "DELETE FROM word_count_queue WHERE id = $1", message.id
            )
```

### 4. The service

It takes resources and other services in `__init__` and creates its own private parts. What has to be started and stopped goes to `init` and `dispose`.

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

The document and its message are written in one transaction: neither exists without the other.

### 5. Who is calling, and what they may do

`app/services/user/authentication.py` says who is calling. The verifier registered in the setup checks the token:

```python
class TokenClaims(BaseModel):
    user_id: UUID


CurrentUser = Annotated[TokenClaims, Depends(BaseTokenVerifier.authenticate)]
```

`access.py` says what they may do. A route that asks for `OwnDocument` cannot get another user's:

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

### 6. The router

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

### 7. The setup

Everything is created in one place: first as variables, then registered. Dependencies are initialized in the order of registration and disposed in the reverse order.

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

`app/api.py` lists the routers:

```python
api = TemplumAPI(
    lambda: AppSetup(config),
    routers=[health_router, document_router],
    fastapi_options={"title": config.APP_NAME},
)
```

## What is in the box

| From `templum`      | What |
| ------------------- | ---- |
| `BaseDependency`    | anything a setup holds: `init`, `dispose` |
| `DependencySetup`   | creates and registers dependencies |
| `BackgroundLoop`    | calls a function again and again, survives its errors |
| `BaseRepository`, `BaseKeyValueStore`, `BaseObjectStorage`, `BaseQueue`, `BaseLocks` | contracts, implemented by batteries or by the project |

| From `templum.runtime.http` | What |
| --------------------------- | ---- |
| `TemplumAPI`, `serve_commands` | the api and the commands that serve it |
| `DependencyInjector`           | `Depends(DependencyInjector.provide(DocumentService))` |
| `BaseTokenVerifier`, `StaticTokenVerifier` | authentication by a bearer token |

| Battery (`templum.batteries.…`) | What | Extra |
| ------------------------------- | ---- | ----- |
| `postgres`  | `PostgresPool` with transactions, `PostgresRepository` | `postgres` |
| `redis`     | `RedisClient`, `RedisKeyValueStore`, `RedisLocks` | `redis` |
| `s3`        | `S3Client`, `S3ObjectStorage` | `s3` |
| `jwt`       | `JwtVerifier`: tokens of Keycloak, Auth0, Google, ... | `jwt` |
| `users`     | `UserService`, `UserTokenVerifier`, `login_router`: passwords, roles, tokens | |
| `scheduler` | `SchedulerService`, `BaseScheduledTask`, `schedule_router`: tasks on cron schedules | |
| `email`     | `BaseEmailSender`, `SmtpEmailSender`, `FakeEmailSender` | |
| `health`    | `HealthChecks`, `health_router` | |

`users` and `scheduler` come with repositories for Postgres; the tables they need are in the docstrings of their `repositories/postgres.py`. `schedule_router` checks no rights itself: include it in a router of your own that does.

## Serving

`serve` has one command per server, each with that server's own options:

```bash
shop serve uvicorn --reload                              # development
shop serve uvicorn --host 0.0.0.0 --workers 4
shop serve gunicorn --bind 0.0.0.0:8000 --workers 4     # templum[gunicorn]
shop serve hypercorn --bind 0.0.0.0:8000                # templum[hypercorn]
```

Options of uvicorn are also settings (`UVICORN__HOST`, `UVICORN__PORT`, `UVICORN__WORKERS`, ...); a flag wins. Every worker process has a setup of its own, with its own background loops.

```bash
docker build -t shop . && docker run -p 8000:8000 shop   # the image sets UVICORN__HOST=0.0.0.0
```

## The generator

| Command                | Generates                              |
| ---------------------- | -------------------------------------- |
| `templum web <name>`   | an api on the runtime, its CLI and CI  |
| `templum empty <name>` | a CLI tool, without the runtime        |

| Flag                 | Default | Meaning                          |
| -------------------- | ------- | -------------------------------- |
| `--output-dir`, `-o` | `.`     | where the project folder is made |
| `--python`, `-p`     | `3.13`  | minimum Python version           |

A generated project depends on the runtime of the generator's minor version. Its `CLAUDE.md` is assembled from fragments in [`templum/templates/_docs`](templum/templates/_docs).

## Developing templum

```bash
uv sync
uv run pytest
```

Tests of the Postgres and Redis batteries are skipped without `TEMPLUM_TEST_POSTGRES_DSN` and `TEMPLUM_TEST_REDIS_URL`.

## License

MIT — see [LICENSE](LICENSE).
