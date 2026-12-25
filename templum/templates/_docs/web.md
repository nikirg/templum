## What this project is

An api on the `templum` runtime. All logic is in **services**; each service has a folder of its own with everything about it. The runtime starts and stops them, injects them into routers and gives contracts for storage; the project writes ordinary Python and SQL.

```text
router.py   → service.py                      HTTP
service.py  → _repository.py, ...  private parts
service.py  → another service                 through its public methods only
              collections.builds.start(...)   and through the subservices it holds
```

All rules below are **required** unless marked as a default.

{% include "_docs/verify.md" %}
---

## Project Structure

```text
app/
├── setup.py          creates and registers everything
├── api.py            the FastAPI app and its routers
├── config.py         settings
├── cli/main.py       commands
├── integrations/<name>/   ways to outside systems
└── services/<name>/
    ├── schemas.py        models the service takes and returns
    ├── exceptions.py     errors of the service
    ├── service.py        logic
    ├── router.py         HTTP and rights
    ├── _repository.py    queries of its own to our data: Postgres, Qdrant, ClickHouse, Redis, S3
    ├── _queue.py         queue, if it has rules of its own
    ├── _<part>.py        any other private part
    └── <part>/           a subservice, with the same files
migrations/           changes of the database schema
tests/
```

* A service has only the files it needs.
* A module with a leading underscore is private: only its own folder imports it.
* `app/` itself holds only `setup.py`, `api.py` and `config.py`. What several parts use belongs to one of them: a model to the service whose data it is, and an integration takes plain values or models of its own.
* `app/api.py`, `app/setup.py`, `app/config.py`, `app/services/`, `app/integrations/`, `migrations/` and `tests/` are the feature zone. CI flags a change outside it for an engineer to review.
