## Storage

A **repository** is the private access of one service to our own data, whatever it is kept in: Postgres, Qdrant, ClickHouse, Redis, S3. A foreign system is an integration of its own, see "Integrations". The setup creates one connection for each storage (`PostgresPool`, `QdrantClient`, `ClickHouseClient`, `RedisClient`, `S3Client`, all in `templum.batteries.integrations.connections`) and passes it to the services; each creates its repositories over it. Several repositories of one service are `_document_repository.py`, `_word_repository.py`.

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

* Without queries of its own a repository needs no class and no `_repository.py`: `self._repository = PostgresRepository(pool, Document)`. The first own query makes it a class, as above, created as `DocumentRepository(pool)`.
* The table is always named after the pydantic title of the model, in the plural. The title is the name of the class: `Document` → `documents`, `UserToken` → `user_tokens`, `Category` → `categories`.{% if kind != 'lib' %} Name the table in the migration so;{% else %} Name the table in the README so;{% endif %} a repository has no `table`. When the class must be called differently, such as `StoredPayer` in `payers`, set `model_config = ConfigDict(title="Payer")` in the model. Renaming a model needs a migration that renames the table.
* CRUD is inherited from `PostgresRepository[Model]`; the model has a field `id`, its fields are the columns. Nested models and dicts are `jsonb`.
* Any other query is a method with its own SQL and a name that says what it returns. No generic filters.
* A repository raises only errors of storage and never imports `exceptions.py`. `create` and `update` raise `ItemAlreadyExists` for a broken unique constraint, `update` raises `ItemNotFound`. The service catches them and raises its own error: `except ItemAlreadyExists as error: raise ClaimNumberTaken(...) from error`. Catch it outside `self._pool.transaction()`: after the error Postgres refuses the rest of the transaction.
* Drivers (`asyncpg`, `redis`, `qdrant_client`, `clickhouse_connect`) are imported only by private modules.
* Values go into SQL only as `$1`, `$2`, never by formatting strings.
* `update` writes the whole row. To change one field, write a method: `set_status(id, status)`.
* A join returns a model of its own through `_fetch_as(Model, sql)`. The method lives in the repository whose items it lists. Reading another service's table in a join is allowed, writing to it is not.
* Writes that belong together go in `async with self._pool.transaction():`. Inside it, no `asyncio.gather`: a transaction has one connection.
{% if kind != 'lib' %}* Tables are changed only by files in `migrations/`. The app never changes the schema itself.{% else %}* A library never changes the schema: its README says which tables it needs, the app creates them.{% endif %}
* Vectors: `QdrantRepository(client, Model, vector_size=384)`, a `BaseVectorRepository`: everything a repository does, and `put_many` and `search`. The model has a field `vector`: `list[float]`, or `dict[int, float]` for a sparse one, which takes no `vector_size`. The collection is named like a table and is made on first use. A search with conditions is a method of a class of your own, over `_search`. Qdrant takes no part in transactions: keep in it only what can be made again.
* Reports over millions of events: `ClickHouseRepository[Model]`, a `BaseAnalyticsRepository`. It only adds, `add_many` with many items at once, and reads by methods of your own: a query with `{name:Type}` for values and a model for its rows, `self._fetch_as(TokensOfDay, self._TOKENS_BY_DAY, since=since)`. Its tables are created by files in `migrations/clickhouse/`. As long as Postgres counts fast enough, no ClickHouse is needed.
* What is written to Qdrant or ClickHouse because of a change in Postgres goes through a queue: push the message in the transaction, and let its reader write.
* Redis: `RedisKeyValueStore(client, Model)`, its keys are prefixed with the name of the model; a class over `RedisClient` for anything else.
* Files: `S3ObjectStorage(s3)`, a `BaseObjectStorage`. What the keys are made of is known by one private repository of the service, such as `_file_repository.py`; keys of one owner share a folder, so that `delete_under("<id>/")` forgets them all.
