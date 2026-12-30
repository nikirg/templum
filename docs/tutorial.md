# A service, step by step

Documents of users; the words of each are counted in the background. It needs Postgres: `uv add 'templum[postgres]'`.

```text
app/services/document/
├── schemas.py        models
├── exceptions.py     errors of the service
├── service.py        logic
├── router.py         HTTP and rights
└── _repository.py    queries of its own
```

## 1. The models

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

## 2. The repository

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

## 3. The queue

A message is pushed, popped and acknowledged. A popped message is hidden for five minutes (`hidden_for`); without an `ack`, after an error or a crash, it comes again:

```python
PostgresQueue(pool, CountWords)
```

The queue is named after its model, like a table: `count_words`. The first `pop` warns in the log about messages of queues the app does not read, which is what a renamed model leaves behind.

A queue forgets a message once it is acknowledged. When people have to see what runs and what failed, to cancel or to retry it, use the battery `tasks`. It keeps tasks in any `BaseRepository` and their order in any `BaseQueue`:

```python
class DocumentService(BaseService):
    def __init__(self, ..., count_words_tasks: TaskService[CountWords]) -> None: ...

    async def count_words(self, task: Task[CountWords]) -> None:
        ...  # the work, on task.body.document_id


# app/setup.py
count_words_task_repository = PostgresRepository(pool, Task[CountWords])
count_words_task_queue = PostgresQueue(pool, Task[CountWords])
count_words_task_service = TaskService[CountWords](
    count_words_task_repository, count_words_task_queue, concurrency=2
)

document_service = DocumentService(document_repository, count_words_task_service)
count_words_task_service.register(document_service.count_words)
```

The task service is made of its model, `TaskService[CountWords]`, and the setup and routes tell it apart from those of other kinds by it: no class of its own is written. Neither is a handler: the method of the service the work belongs to does the task.

`add(Task(body=CountWords(...)))` queues a task; `get`, `cancel` and `retry` take its id. Every kind of work has a service, a table and a queue of its own, here `count_words_tasks`, so slow tasks of one kind do not hold up another.

Another broker, or other rules of hiding and retrying, is a class of the project over the contract `BaseQueue`: `push`, `pop`, `heartbeat` (whoever popped the message still works on it, keep it hidden), `ack`.

## 4. The service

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

## 5. Who is calling

The verifier registered in the setup checks the token and returns what it says about its owner, a model from `app/services/user/schemas.py`:

```python
class TokenClaims(BaseModel):
    user_id: UUID
```

A route gets it with `Depends(BaseTokenVerifier.authenticate)`; without a valid token the answer is 401.

## 6. The router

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

## 7. The setup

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
