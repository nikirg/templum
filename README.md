# Templum

[![PyPI version](https://img.shields.io/pypi/v/templum)](https://pypi.org/project/templum/)
[![PyPI downloads](https://img.shields.io/pypi/dm/templum)](https://pypi.org/project/templum/)

Templum is an opinionated Python framework that helps LLMs write clean code fast. Every part of a project has one place and one way to be written, so an agent spends its effort on your logic, not on the architecture.

```bash
uvx templum web shop    # an api on FastAPI
uvx templum cli shop    # a command line tool
uvx templum lib shop    # a library

cd shop
uv run shop serve uvicorn --reload    # of the api: http://localhost:8000/docs
```

## Why an agent writes well here

- **It knows the rules**: every project comes with a `CLAUDE.md`: the layers, the style, examples.
- **It writes less**: storages, queues, users and authentication are ready.
- **It starts from stubs**: `uv run templum add service <name>` lays out the files and says what goes where.
- **It sees its mistakes**: `uv run templum check` takes about a second, fixes what it can and names what is wrong.

## How a project is made

```text
app/
├── setup.py              creates everything, in one place
├── api.py                a plain FastAPI app
├── services/document/    decides: business logic
│   ├── service.py
│   ├── router.py         HTTP and rights
│   ├── schemas.py
│   ├── exceptions.py
│   └── _repository.py    private: SQL
└── integrations/         reach outside: other systems, decide nothing
```

```python
class DocumentRepository(PostgresRepository[Document]):
    """`get`, `create`, `update`, `delete` are inherited."""

    async def list_by_user(self, user_id: UUID) -> list[Document]:
        return await self._fetch(
            "SELECT * FROM documents WHERE created_by = $1", user_id
        )


class DocumentService(BaseService):
    def __init__(self, pool: PostgresPool) -> None:
        self._repository = DocumentRepository(pool)

    async def list_by_user(self, user_id: UUID) -> list[Document]:
        return await self._repository.list_by_user(user_id)


class AppSetup(DependencySetup):
    def __init__(self, config: Config) -> None:
        pool = PostgresPool(config.POSTGRES)
        document_service = DocumentService(pool)

        self.register(pool)
        self.register(document_service)
```

## Batteries

- **Services**: users, tasks, scheduler, health.
- **Integrations**: Postgres, Redis, Qdrant, ClickHouse, S3, email, JWT.

A driver is installed only when asked for: `uv add 'templum[web,postgres]'`.

## More

- [A service, step by step](https://github.com/nikirg/templum/blob/master/docs/tutorial.md): from the models to the router
- [Reference](https://github.com/nikirg/templum/blob/master/docs/reference.md): the runtime, the batteries, serving, the rules of the check

To work on templum itself: `uv sync`, `uv run pytest`. Tests of the storages need `TEMPLUM_TEST_POSTGRES_DSN`, `TEMPLUM_TEST_REDIS_URL`, `TEMPLUM_TEST_QDRANT_URL` and `TEMPLUM_TEST_CLICKHOUSE_DSN`, and are skipped without them.

[MIT](https://github.com/nikirg/templum/blob/master/LICENSE)
