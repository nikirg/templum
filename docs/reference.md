# Reference

## The runtime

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

## Batteries

A battery is a part that is ready to use. There are two kinds of them, as of the code of a project: a **service** has rules of its own, an **integration** is a way to something outside of the process.

| `templum.batteries.services.…` | What |
| ------------------------------ | ---- |
| `users`     | `User`, `UserService`, `UserTokenVerifier`, `SessionCookie`, `login_router`: passwords, roles, tokens; `class Employee(User)` adds fields |
| `tasks`     | `Task`, `TaskService[Model]`: long work that is remembered, cancelled and retried, done by a method of a service |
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

A generated project depends on the runtime of the generator's minor version. Its `CLAUDE.md` is assembled from fragments in [`templum/templates/_docs`](../templum/templates/_docs).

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
