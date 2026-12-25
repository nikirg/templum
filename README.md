# Templum

[![PyPI version](https://img.shields.io/pypi/v/templum)](https://pypi.org/project/templum/)
[![PyPI downloads](https://img.shields.io/pypi/dm/templum)](https://pypi.org/project/templum/)

Templum generates a project, an api, a command line tool or a library, and gives it a small runtime: a setup that creates and starts everything, contracts for storage and queues, background loops, authentication. The rest is ordinary Python: services, SQL and routers.

```text
router.py      HTTP: who is calling, what they may do, errors into statuses
    │
service.py     business logic, background work
    │
_repository.py                private: SQL, Qdrant, ClickHouse, Redis, S3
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
├── router.py         HTTP and rights
└── _repository.py    queries of its own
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

`get`, `get_many`, `get_page`, `create`, `update` and `delete` are inherited: a field of the model is a column of the table. A broken unique constraint is `ItemAlreadyExists`, which the service turns into an error of its own. The table is named after the title of the model, `Document` → `documents`; pydantic makes the title from the name of the class, `ConfigDict(title=...)` changes it. Without queries of its own a repository needs no class: `PostgresRepository(pool, Document)`. Other queries are methods with their SQL:

```python
class DocumentRepository(PostgresRepository[Document]):
    async def list_by_user(self, user_id: UUID) -> list[Document]:
        return await self._fetch(
            "SELECT * FROM documents WHERE created_by = $1 ORDER BY title", user_id
        )

    async def set_word_count(self, id: UUID, word_count: int) -> None:
        await self._execute(
            "UPDATE documents SET word_count = $2 WHERE id = $1", id, word_count
        )
```

The tables, this one and that of the queues, are created by a migration, with whatever tool the project uses:

```sql
CREATE TABLE documents (
    id uuid PRIMARY KEY,
    title text NOT NULL,
    text text NOT NULL,
    created_by uuid NOT NULL,
    word_count integer
);
CREATE INDEX ON documents (created_by);

CREATE TABLE queue_messages (
    id uuid PRIMARY KEY,
    queue text NOT NULL,
    body jsonb NOT NULL,
    visible_at timestamptz NOT NULL
);
CREATE INDEX ON queue_messages (queue, visible_at);
```

### 3. The queue

A message is pushed, popped and acknowledged. A popped message is hidden for five minutes (`hidden_for`); without an `ack`, after an error or a crash, it comes again:

```python
PostgresQueue(pool, CountWords)
```

The queue is named after its model, like a table: `count_words`. The first `pop` warns in the log about messages of queues the app does not read, which is what a renamed model leaves behind.

A queue forgets a message once it is acknowledged. When people have to see what runs and what failed, to cancel or to retry it, use the battery `tasks`. It keeps tasks in any `BaseRepository` and their order in any `BaseQueue`:

```python
class CountWordsTaskService(TaskService[CountWords]): ...


class CountWordsHandler(BaseTaskHandler[CountWords]):
    def __init__(self, document_service: DocumentService) -> None:
        self._document_service = document_service

    async def handle(self, task: Task[CountWords]) -> None:
        await self._document_service.count_words(task.body.document_id)


# app/setup.py
count_words_task_repository = PostgresRepository(pool, Task[CountWords])
count_words_task_queue = PostgresQueue(pool, Task[CountWords])
count_words_task_service = CountWordsTaskService(
    count_words_task_repository, count_words_task_queue, concurrency=2
)

document_service = DocumentService(document_repository, count_words_task_service)
count_words_handler = CountWordsHandler(document_service)
count_words_task_service.register(count_words_handler)
```

`add(Task(body=CountWords(...)))` queues a task; `get`, `cancel` and `retry` take its id. Every kind of work has a service, a table and a queue of its own, here `count_words_tasks`, so slow tasks of one kind do not hold up another.

Another broker, or other rules of hiding and retrying, is a class of the project over the contract `BaseQueue`: `push`, `pop`, `heartbeat` (whoever popped the message still works on it, keep it hidden), `ack`.

### 4. The service

It takes resources and other services in `__init__` and creates its own private parts. What has to be started and stopped goes to `init` and `dispose`.

```python
class DocumentService(BaseService):
    def __init__(self, pool: PostgresPool) -> None:
        self._pool = pool
        self._repository = DocumentRepository(pool)
        self._queue = PostgresQueue(pool, CountWords)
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

### 5. Who is calling

The verifier registered in the setup checks the token and returns what it says about its owner, a model from `app/services/user/schemas.py`:

```python
class TokenClaims(BaseModel):
    user_id: UUID
```

A route gets it with `Depends(BaseTokenVerifier.authenticate)`; without a valid token the answer is 401.

### 6. The router

What the caller may do is said by functions at the top of the router: a route that depends on `_own_document` cannot get another user's. Every dependency is written out in the parameters: a route is read without following links.

```python
document_router = APIRouter(prefix="/documents", tags=["documents"])


async def _own_document(
    document_id: UUID,
    user: TokenClaims = Depends(BaseTokenVerifier.authenticate),
    documents: DocumentService = Depends(DependencyInjector.provide(DocumentService)),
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


@document_router.post("", status_code=status.HTTP_201_CREATED)
async def create_document(
    body: DocumentCreate,
    user: TokenClaims = Depends(BaseTokenVerifier.authenticate),
    documents: DocumentService = Depends(DependencyInjector.provide(DocumentService)),
) -> Document:
    return await documents.create(body, user.user_id)


@document_router.get("")
async def list_documents(
    user: TokenClaims = Depends(BaseTokenVerifier.authenticate),
    documents: DocumentService = Depends(DependencyInjector.provide(DocumentService)),
) -> list[Document]:
    return await documents.list_by_user(user.user_id)


@document_router.get("/{document_id}")
async def get_document(
    document: Document = Depends(_own_document),
) -> Document:
    return document


@document_router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document: Document = Depends(_own_document),
    documents: DocumentService = Depends(DependencyInjector.provide(DocumentService)),
) -> None:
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
        postgres_health_check = PostgresHealthCheck(pool)
        health_checks = HealthChecks([postgres_health_check])

        self.register(pool)
        self.register(token_verifier, as_type=BaseTokenVerifier)
        self.register(document_service)
        self.register(health_checks)
```

`app/api.py` is a plain FastAPI app. Its lifespan is that of the setup:

```python
config = Config()
setup = AppSetup(config)

api = FastAPI(title=config.APP_NAME, lifespan=setup.lifespan)
api.include_router(health_router)
api.include_router(document_router)
```

## What is in the box

| From `templum`      | What |
| ------------------- | ---- |
| `BaseService`       | what a setup creates, starts and stops: `init`, `dispose` |
| `DependencySetup`   | creates and registers dependencies; `async with AppSetup(config) as setup:` runs a command or a script inside of it |
| `BackgroundLoop`    | calls a function again and again, survives its errors |
| `CurrentSettings`, `fixed_settings` | settings that may change while the app runs: a function that gives them as they are now |
| `BaseRepository`, `BaseVectorRepository`, `BaseAnalyticsRepository`, `BaseKeyValueStore`, `BaseObjectStorage`, `BaseQueue`, `BaseLocks` | interfaces, implemented by batteries or by the project |

| From `templum.runtime.http` | What |
| --------------------------- | ---- |
| `serve_commands` | the commands that serve the api |
| `DependencyInjector`           | `Depends(DependencyInjector.provide(DocumentService))` |
| `BaseTokenVerifier`, `StaticTokenVerifier` | authentication by a bearer token |

A battery is a part that is ready to use. There are two kinds of them, as of the code of a project: a **service** has rules of its own, an **integration** is a way to something outside of the process.

| `templum.batteries.services.…` | What |
| ------------------------------ | ---- |
| `users`     | `User`, `UserService`, `UserTokenVerifier`, `SessionCookie`, `login_router`: passwords, roles, tokens; `class Employee(User)` adds fields |
| `tasks`     | `Task`, `TaskService`, `BaseTaskHandler`: long work that is remembered, cancelled and retried |
| `scheduler` | `SchedulerService`, `BaseScheduledTask`, `schedule_router`: tasks on cron schedules |
| `health`    | `HealthChecks`, `health_router`; the checks are in `impl/` |

| `templum.batteries.integrations.…` | Interface | In `impl/` | Extra |
| ---------------------------------- | --------- | ---------- | ----- |
| `repositories`           | `BaseRepository`: models read and written by id | `postgres.py`: `PostgresRepository` | `postgres` |
| `vector_repositories`    | `BaseVectorRepository`: models found by their vectors, dense or sparse | `qdrant.py`: `QdrantRepository` | `qdrant` |
| `analytics_repositories` | `BaseAnalyticsRepository`: events added in batches and counted by reports | `clickhouse.py`: `ClickHouseRepository` | `clickhouse` |
| `queues`                 | `BaseQueue`: messages processed later | `postgres.py`: `PostgresQueue` | `postgres` |
| `key_value`              | `BaseKeyValueStore`: models under string keys | `redis.py`: `RedisKeyValueStore` | `redis` |
| `locks`                  | `BaseLocks`: locks shared by processes | `redis.py`: `RedisLocks` | `redis` |
| `object_storage`         | `BaseObjectStorage`: files, read whole or in part, listed and deleted by folder | `s3.py`: `S3ObjectStorage` | `s3` |
| `email`                  | `BaseEmailSender` | `smtp.py`: `SmtpEmailSender`, `fake.py`: `FakeEmailSender` | |
| `jwt`                    | | `JwtVerifier`: tokens of Keycloak, Auth0, Google, ... | `jwt` |
| `connections`            | | `PostgresPool` with transactions, `RedisClient`, `QdrantClient`, `ClickHouseClient`, `S3Client` and their configs | that of the storage |

What services see is in `base.py`, `schemas.py` and `exceptions.py` of a folder, what it is done with is in `impl/`. A connection is apart, since several of them share it:

```python
from templum.batteries.integrations.connections.postgres import PostgresPool
from templum.batteries.integrations.queues.impl.postgres import PostgresQueue
from templum.batteries.integrations.repositories.impl.postgres import PostgresRepository
```

A driver of a storage is installed only with its extra: `uv add 'templum[web,postgres]'` brings neither Qdrant nor ClickHouse. A battery imported without its extra says which one to add.

`users` and `scheduler` come with repositories for Postgres; the tables they need are in the docstrings of their `repositories/impl/postgres.py`. `tasks` works with any `BaseRepository` and `BaseQueue`; its table for Postgres is in its docstring. `schedule_router` checks no rights itself: include it in a router of your own that does.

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
| `templum cli <name>`   | a command line tool: commands, services and their setup, no FastAPI |
| `templum lib <name>`   | a library other projects import: only services and integrations, in a package of its own name |

All three have the same `services/` and `integrations/`; they differ in what is around them. A library has no setup, no settings and no HTTP: the app that uses it creates its services and registers them, as it does with the batteries of templum. In `pyproject.toml` it names its package, `[tool.templum] package = "word_count"`; without it the package is `app`.

In a project of any kind:

| Command                              | Adds                                    |
| ------------------------------------ | --------------------------------------- |
| `uv run templum add service <name>`  | `app/services/<name>/`: models, errors, the service and its router with stubs; the router only where there is an `api.py`, `--no-router` leaves it out; `<main>/<name>` adds a part of a service |
| `uv run templum add integration <name>` | `app/integrations/<name>/`: the way to an outside system: its calls with stubs, models, errors and settings |

Every file starts with a docstring that says what belongs there. The commands print what is left to write in `setup.py`, `api.py` and `config.py`; they change no existing file.

| Flag                 | Default | Meaning                          |
| -------------------- | ------- | -------------------------------- |
| `--output-dir`, `-o` | `.`     | where the project folder is made |
| `--python`, `-p`     | `3.13`  | minimum Python version           |

A generated project depends on the runtime of the generator's minor version. Its `CLAUDE.md` is assembled from fragments in [`templum/templates/_docs`](templum/templates/_docs).

## The check

`uv run templum check` in a project runs ruff, ty and the rules of templum. What ruff and ty can fix they fix at once, so only the rest is left to a person or an agent; `--no-fix`, for CI, changes nothing. `Annotated` and values formatted into SQL are refused by ruff, set up in `pyproject.toml`. The rules of templum read the code without running it:

* two models under one name in one storage, two queues or Redis stores of one model;
* a private module (`_repository.py`) imported from outside its folder;
* a part of another service (`collection/build/`) used past its main service;
* an implementation (`impl/`) imported past its interface;
* HTTP, the router layer, `app.config`, `app.setup` or `app.api` in a service;
* SQL or a database driver outside private modules; an error of the service in a repository;
* `include_router` in a loop; an object created inside the arguments of another call in `setup.py` and `api.py`.

A call of `super()` is a warning, except in the constructor of an exception: it may be needed, but often shows that a class does the work of another layer. Warnings do not fail the check. A place that is right is marked with a reason, `# templum: ok, the parent also writes the history`, and is not reported again. A service or integration with stubs or `TODO` left is a warning too: `app/services/payer: added but not written: ...`.

## Developing templum

```bash
uv sync
uv run pytest
```

Tests of the Postgres, Redis, Qdrant and ClickHouse batteries are skipped without `TEMPLUM_TEST_POSTGRES_DSN`, `TEMPLUM_TEST_REDIS_URL`, `TEMPLUM_TEST_QDRANT_URL` and `TEMPLUM_TEST_CLICKHOUSE_DSN`.

## License

MIT — see [LICENSE](LICENSE).
