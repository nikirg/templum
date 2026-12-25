## What this project is

A library on the `templum` runtime: other projects import it, nothing here runs by itself. All logic is in **services**; each service has a folder of its own with everything about it.

```text
the app that uses it → service.py  creates it, starts and stops it
service.py  → _repository.py, ...  private parts
service.py  → another service      through its public methods only
```

All rules below are **required** unless marked as a default.

{% include "_docs/verify.md" %}
---

## Project Structure

```text
{{ package }}/
├── integrations/<name>/   ways to outside systems
└── services/<name>/
    ├── schemas.py        models the service takes and returns
    ├── exceptions.py     errors of the service
    ├── service.py        logic
    ├── _repository.py    queries of its own to our data: Postgres, Qdrant, ClickHouse, Redis, S3
    ├── _<part>.py        any other private part
    └── <part>/           a subservice, with the same files
tests/
```

* A service has only the files it needs.
* A module with a leading underscore is private: only its own folder imports it.
* `{{ package }}/` itself holds only the two folders. What several parts use belongs to one of them: a model to the service whose data it is, and an integration takes plain values or models of its own.

---

## The app that uses it

A library is made like a battery of templum: it has no setup, no `Config`, no HTTP and no commands. The app creates its services with everything they need and registers them in its own setup:

```python
class AppSetup(DependencySetup):
    def __init__(self, config: Config) -> None:
        pool = PostgresPool(config.POSTGRES)
        document_service = DocumentService(pool)

        self.register(pool)
        self.register(document_service)
```

Where this guide says "the setup", it is the one of that app; in tests it is a fixture.

* Every module, class and method without a leading underscore is public: other projects may use it, so changing it breaks them. Keep public only what they need.
* Take from the app what it may already have: connections, storage by its contract (`BaseKeyValueStore`, `BaseObjectStorage`), settings. Never open a second pool.
* Take an extra of templum only for what the library itself imports: `uv add 'templum[postgres]'`. With only contracts in it no extra is needed; the app installs the driver.
* The version of templum is shared with the app: keep its bounds wide enough, `~=`, not `==`.
