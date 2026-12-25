## Services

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

* A service in `{{ package }}/services/` does a business task. Pools, clients, repositories and queues are not named `...Service`.
* It inherits `BaseService`, as does everything the setup registers. Do not call `super().__init__()`: there is nothing to call.
* `__init__` takes resources (a pool, a client) and other services. It never reads the config, opens a connection or creates another public service.
* It creates its own private parts from what it was given. Who creates a part with `init` and `dispose` also calls them.
* `__init__` starts nothing. What must be started and stopped goes to `init` and `dispose`.
* {% if kind == 'web' %}A service knows nothing about HTTP and rights: no `HTTPException`, no `Request`.{% else %}A service knows nothing about who calls it: it prints nothing and does not exit.{% endif %} It raises errors from its `exceptions.py`.
* A part needed by a second service becomes a service of its own, in its own folder.
* Split a big service by the data its methods work with. A private part never takes its parent.

### Subservices

What exists only inside something else is not a service beside it but a part of it: a build is a build *of a collection*, so it lives in `services/collection/build/`. Few main services, each with its parts, are easier to read than thirty equal ones.

```python
class CollectionService(BaseService):
    def __init__(
        self, pool: PostgresPool, documents: DocumentService, builds: BuildService
    ) -> None:
        self.documents = documents
        self.builds = builds
        self._records = CollectionRecords(pool)


await collection_service.builds.start(collection, user.id)
```

* The setup creates the parts first, passes them to the main service, and registers only the main one. {% if kind == 'web' %}Routes{% else %}Callers{% endif %} ask for the main service too.
* The main service has no methods that only call a part, such as `start_build`.
* The main service calls `init` and `dispose` of its parts that have them.
* A part never takes the main service. What several parts need of it (`get`, a change under a lock) is a private `_records.py` of the main service, which each creates over the pool.
* A handler of a task is not a part: it may take the main service.
* Parts may use each other, in one direction. Another service imports only their `schemas.py` and `exceptions.py`{% if kind == 'web' %}; a router also their `router.py`{% endif %}.
* One level only: no subservices of subservices.
