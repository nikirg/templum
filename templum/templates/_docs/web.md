# Development Guide

## What this project is

The core of a product: **entities**, the **routers** that expose them over HTTP, and **handlers** that react to writes of entities. It runs on the `templum` runtime, which owns storage, transactions, the run queue and the `/runs` api. The project holds only what is specific to the product.

Every process starts by writing an entity: a user writes one through a router, a handler writes one, or a schedule creates one on its slot. Handlers react to those writes. **Business logic lives only in handlers.** Every entity is read and written through its `EntityService` from the runtime; the project never writes services. Routers translate HTTP, handlers decide.

```text
router  → EntityService[Entity]      (HTTP)
handler → EntityService[Entity]      (reaction to a write)
```

### Rule levels

* **Required** — must be followed; a reviewer rejects the change otherwise.
* **Default** — the preferred convention unless there is a clear reason otherwise.

---

## Kinds of change

### Required

Every feature is made of these changes and only these:

| Change                              | Where                                          |
| ----------------------------------- | ---------------------------------------------- |
| Add or change an entity             | `app/domains/<entity>/entity.py`               |
| Add or change its request models    | `app/domains/<entity>/schemas.py`              |
| Add or change its router            | `app/domains/<entity>/router.py`               |
| Add or change its access policy     | `app/domains/<entity>/access.py`               |
| Add or change its handlers          | `app/domains/<entity>/handlers/<handler>.py`   |
| Add or change a query               | `app/queries/<query>/`                         |
| Add or change a client              | `app/clients/<client>/`                        |
| Wire any of the above               | `app/setups/local.py`, `app/routers.py`        |
| Test any of the above               | `tests/`                                       |

These paths are the **feature zone**. Everything else (`app/api.py`, `app/cli/`, `app/config.py`, `pyproject.toml`, CI, Dockerfile) is the **framework zone**. Entity services (`EntityService`), dependency injection (`DependencySetup`, `DependencyInjector`) and authentication (`StaticTokenAuthenticator`, `CurrentPrincipal`) come from `templum.runtime.http`; they are not part of the project.

* Do not change the framework zone as part of a feature. If a feature seems to need it (a new dependency, a new setting, a new kind of code), stop and ask the engineer.
* CI runs `scripts/check_feature_paths.py`: a pull request that touches the framework zone fails that check and needs an engineer's review.
* Do not add code of other kinds: no background loops, no workers, no helpers modules outside a domain. If the task does not fit the kinds above, ask.

---

## Project Structure

```text
app/
├── api.py                   # framework: the api, its FastAPI options and middleware (`api.fastapi`)
├── cli/
│   └── main.py              # framework: the CLI, its commands listed (`serve` among them)
├── config.py                # framework: settings and setup selection
├── setups/
│   └── local.py             # feature: creates services, clients, registers handlers
├── routers.py               # feature: every router, listed
├── domains/
│   └── <entity>/
│       ├── entity.py        # the entity model
│       ├── schemas.py       # request bodies of its router
│       ├── router.py        # optional: its HTTP api
│       ├── access.py        # optional: who may do what through the api
│       └── handlers/        # at most two: one transactional, one background
│           └── <handler>.py # one handler per file
├── queries/
│   └── <query>/
│       ├── query.py         # the question (`Query`) and its answer model
│       ├── handler.py       # the one handler that answers it
│       └── router.py        # optional: its HTTP api
└── clients/
    └── <client>/
        ├── base.py          # the interface handlers depend on
        ├── errors.py        # the one error the client raises
        ├── config.py        # its settings model
        ├── <backend>.py     # the real implementation
        └── fake.py          # the fake for tests
tests/
├── domains/<entity>/        # test_router.py, test_<handler>.py
└── queries/<query>/         # test_router.py, test_handler.py
```

---

## Entities

### Required

* An entity is a `DomainEntity` subclass with typed fields; its name in runs is the class name in snake case (`ClaimCheck` → `claim_check`).
* Do not declare `id`, `created_at`, `updated_at`, `created_by`, `updated_by`: the runtime fills them on every write.
* Invariants of one entity are pydantic validators on the entity. Invariants across entities are transactional handlers (below).
* Every fact of an entity is a typed field of its own (`str`, `int`, `Decimal`, `date`, `datetime`, `UUID`, an enum, `list[str]`, `X | None`): in Postgres it is a column of that type. A nested model or `dict[str, Any]` is stored as one `jsonb` value: use it only for a value that is one whole (an address, a payload received from outside), never to hold fields that are filtered, counted or referenced. A field that needs one is promoted to a field of its own.
* A child entity refers to its parent by a field `<parent>_id: Ref[Parent]`: the database refuses a child naming no parent and the delete of a parent still named. A child that lives and dies with its parent is `OwnedBy[Parent]`: deleting the parent deletes it in the same transaction, without running its handlers. Several references (many-to-many) are `Refs[Other]`, found with `Has(id)` and not enforced. A reference is a `UUID` to the code; it may be optional (`Ref[Payer] | None`).
* An entity that is useless after some time declares how long it is kept: `class ClaimCheck(DomainEntity, retention=Retention(keep=timedelta(days=30)))`, optionally `by=` another datetime field and `where=` (as in `find`, e.g. only finished ones). The runtime deletes expired entities in the background without running `on_deleted` handlers; pass `run_handlers=True` when they must react. Never write a handler or a schedule that deletes old entities. Finished runs are deleted only when the setup sets `self.retention_loop = RetentionLoop(self.run_service, keep_finished_runs=timedelta(days=14))`.
* An entity that is written or read many times a second and may be lost (presence, typing, live counters) is stored in Redis: its repository gets `RedisDatabase` in the setup, nothing else changes in its code. It must have a retention, may refer to Postgres entities, and no Postgres entity may refer to it. Business data never goes there. Its tests use `ExpiringMemoryDatabase` in place of `RedisDatabase`.
* A business status is a plain field written by handlers (`status: ClaimStatus`). Whether handlers are still processing the entity is what `RunTracker.processing` shows; do not mirror it in fields.
* A request for work is itself an entity: to "check claims of payer X for a period", create a `ClaimsCheck` entity with those fields; a handler reacts to its creation and writes the outcome back to it.
* Time in an entity that may be created by a schedule is relative to its creation (`lookback_days: int`, `as_of: date | None` meaning "the creation date"), never an absolute date baked into the schedule.

```python
from enum import StrEnum

from templum import DomainEntity, Ref

from app.domains.payer.entity import Payer


class ClaimStatus(StrEnum):
    NEW = "new"
    SUBMITTED = "submitted"


class Claim(DomainEntity):
    payer_id: Ref[Payer]
    number: str
    amount_cents: int
    status: ClaimStatus = ClaimStatus.NEW
```

---

## Services

Every entity has one `EntityService[Entity]` from the runtime, created in the setup. It is the only way to read and write the entity, for routers and handlers alike; the project never writes a service of its own and never touches a repository.

| Method                                         | Does                                                        |
| ---------------------------------------------- | ----------------------------------------------------------- |
| `get(id)` / `get_existing(id)`                 | the entity, or `None` / `EntityNotFound`                    |
| `find(where, limit=, offset=)`                 | entities whose fields equal `where`, oldest first; a value of `where` may be `AnyOf([...])` (one of them) or `Has(x)` (a list holding it) |
| `count(where)` / `count_by(field, where)`      | how many match, in total or for each value of `field`, counted by the database: never `len(find(...))` |
| `create(entity, author, options)`              | writes a new entity, returns `WriteResult` (item and runs)  |
| `update(entity, author, options)`              | writes the whole entity; changed fields are found by diff   |
| `update_fields(id, changes, author, options)`  | reads the current entity and writes it with `changes`       |
| `delete(id, author, options)`                  | deletes it                                                  |
| `transaction()`                                | `async with`: writes inside commit or roll back together    |

What happens on a write is decided only by the entity's handlers, registered with `register_handlers`.

---

## Routers

A router is a transport wrapper: parse the request, check access, call a service, shape the response.

### Required

* Write every route explicitly in `app/domains/<entity>/router.py` with a module-level `router = APIRouter(...)`, and list it in `app/routers.py`.
* Get entity services through `Depends(DependencyInjector.provide(EntityService[Entity]))`, the caller through `CurrentPrincipal`, the run tracker through `Depends(DependencyInjector.provide(RunTracker))`. Never take a repository.
* Request bodies are models from `schemas.py` (`ClaimCreate`, `ClaimUpdate`) listing exactly what a client may send: never the entity itself, never ids of parents, statuses or other fields handlers own. Wrap them in `WriteRequest[...]` so the client can pass write options and `wait`.
* Responses are `EntityResponse[Entity]` (an entity with its `processing`), `EntityWriteResponse[Entity]` (after a write, with the runs it started, waited for with `run_tracker.wait(written.runs, body.wait)`) and `EntityPage[Entity]`.
* Before every write, ask the entity's access policy (`can_create`, `can_update`, `can_delete`) and `raise AccessDenied(...)` when it refuses. An entity the caller may not read (`can_read`, `read_filter`) is answered as missing: `raise EntityNotFound(...)`.
* Raise the runtime's errors as they are; the app turns them into status codes (`AccessDenied` 403, `EntityNotFound` 404, `EntityBusy` 409, `WriteRejected` 422). Use `status.HTTP_*` constants for success codes.
* The only conditions in a route are access checks and "not found". Anything else (`if` on a status, a call to a client, a computation) is business logic and belongs in a handler: an entity's handler for a change, a query's handler for a read (see Queries).

### Nested paths

A child entity is served under its parent: `/payers/{payer_id}/claims`, `/payers/{payer_id}/claims/{claim_id}`.

* Every route of a child first reads the parent through the parent's `EntityService` and checks the parent's policy (`can_read`); a missing or unreadable parent is `EntityNotFound`. This also hides the children of parents the caller cannot see.
* The parent id comes only from the path: it is set on the child at creation and is never in a request model, so a child cannot be moved to another parent through the api.
* A child read by id must belong to the parent in the path, else `EntityNotFound`.
* One level only: a grandchild is served under its nearest parent (`/claims/{claim_id}/notes`), not under the whole chain.
* What happens to children when a parent is deleted is a handler's decision: a transactional handler on the parent's `on_deleted` rejects the delete (`WriteRejected`), or a handler deletes the children.

```python
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, status
from templum import EntityNotFound, EntityService
from templum.runtime.http import (
    CurrentPrincipal,
    DependencyInjector,
    EntityPage,
    EntityWriteResponse,
    RunTracker,
    WriteRequest,
)

from app.domains.claim.entity import Claim
from app.domains.claim.schemas import ClaimCreate
from app.domains.payer.access import PayerAccess
from app.domains.payer.entity import Payer

router = APIRouter(prefix="/payers/{payer_id}/claims", tags=["claims"])
payer_access = PayerAccess()

Payers = Annotated[
    EntityService[Payer], Depends(DependencyInjector.provide(EntityService[Payer]))
]
Claims = Annotated[
    EntityService[Claim], Depends(DependencyInjector.provide(EntityService[Claim]))
]
Runs = Annotated[RunTracker, Depends(DependencyInjector.provide(RunTracker))]


async def _readable_payer(
    payers: EntityService[Payer], payer_id: UUID, principal: CurrentPrincipal
) -> None:
    payer = await payers.get(payer_id)
    if payer is None or not payer_access.can_read(principal, payer):
        raise EntityNotFound(f"payer {payer_id}")


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_claim(
    payer_id: UUID,
    body: WriteRequest[ClaimCreate],
    principal: CurrentPrincipal,
    payers: Payers,
    claims: Claims,
    runs: Runs,
) -> EntityWriteResponse[Claim]:
    await _readable_payer(payers, payer_id, principal)
    claim = Claim(payer_id=payer_id, **body.data.model_dump())
    written = await claims.create(claim, principal.as_author(), body.options)
    return EntityWriteResponse(
        item=written.item, runs=await runs.wait(written.runs, body.wait)
    )


@router.get("")
async def list_claims(
    payer_id: UUID,
    principal: CurrentPrincipal,
    payers: Payers,
    claims: Claims,
    limit: int = 50,
    offset: int = 0,
) -> EntityPage[Claim]:
    await _readable_payer(payers, payer_id, principal)
    found = await claims.find({"payer_id": payer_id}, limit=limit, offset=offset)
    return EntityPage(items=found)
```

---

## Access policies

An entity without `access.py` is open to every authenticated caller. A policy decides per caller; routers ask it, handlers never do.

```python
from typing import Any

from templum import AccessPolicy, Principal

from app.domains.payer.entity import Payer


class PayerAccess(AccessPolicy[Payer]):
    def can_create(self, principal: Principal, entity: Payer) -> bool:
        return True

    def can_update(self, principal: Principal, current: Payer, updated: Payer) -> bool:
        return current.owner_id == principal.user_id

    def can_delete(self, principal: Principal, current: Payer) -> bool:
        return False

    def read_filter(self, principal: Principal) -> dict[str, Any] | None:
        return {"owner_id": principal.user_id}
```

---

## Handlers

A handler reacts to writes of one entity. The entity is the generic parameter; the writes are class arguments. An entity has at most two handlers: one transactional and one in the background.

```python
from pydantic import BaseModel
from templum import EntityHandler, EntityService, RunContext, RunSkipped

from app.clients.payer_portal.base import PayerPortal
from app.domains.claim.entity import Claim, ClaimStatus


class ClaimSubmitted(BaseModel):
    portal_reference: str


class SubmitClaim(EntityHandler[Claim, ClaimSubmitted], on_created=True):
    def __init__(self, claims: EntityService[Claim], payer_portal: PayerPortal) -> None:
        self.claims = claims
        self.payer_portal = payer_portal

    async def run(self, entity_snapshot: Claim, context: RunContext) -> ClaimSubmitted:
        if entity_snapshot.amount_cents <= 0:
            raise RunSkipped("nothing to submit")
        with context.progress.step("submit", "Submit the claim to the payer portal"):
            reference = await self.payer_portal.submit(entity_snapshot)
        await self.claims.update_fields(
            entity_snapshot.id,
            {"status": ClaimStatus.SUBMITTED, "portal_reference": reference},
            context.author,
        )
        return ClaimSubmitted(portal_reference=reference)
```

### Subscription

* `on_created=True`, `on_deleted=True`.
* `on_updated=True` reacts to any change; `on_updated=(Claim.status, Claim.amount_cents)` only to changes of those fields. Always list fields as `Entity.field`, never as strings: the type checker checks them.
* A write made by a handler never starts the same handler again.
* A handler subscribed to several writes tells them apart by `context.operation` (`WriteOperation.CREATED`, `UPDATED`, `DELETED`) and `context.changed_fields`.
* On a write, the transactional handler runs first, inside the write; the background handler runs after the commit. Runs of one handler for one entity execute strictly one after another.

### Kinds of handler

| Base class                          | Runs                                  | Use for                                                    |
| ----------------------------------- | ------------------------------------- | ---------------------------------------------------------- |
| `EntityHandler[Entity, Result]`     | in the background, after the commit   | almost everything; `run` returns the result of the run     |
| `StreamingEntityHandler[Entity, Chunk]` | in the background                 | output a client reads while it is produced (an LLM reply); `run` yields chunks, the final text is saved to an entity |
| `TransactionalEntityHandler[Entity, Result]` | inside the write's transaction | invariants across entities: `raise WriteRejected(reason)` rejects the write (422) and rolls back everything |

### Required

* At most one transactional and one background handler per entity. Several things to do on one write are steps of that one handler, in order. A process that continues later (wait for a decision, then act on it) is one handler that sleeps between steps, or a separate entity with its own handlers.
* Depend on entity services (`EntityService[Entity]`, any entity's, its own included) and clients, passed to the constructor; never on repositories.
* `run` gets `entity_snapshot`: the entity as the write left it (as it was before, for a delete). It is what happened, not the current state: read the current state through the service when the handler needs it.
* Pass `context.author` to every write.
* `return` only the findings of the run (a typed model or `None`), never ids of entities it created: those are visible through `created_by`.
* Unmet preconditions are `raise RunSkipped(reason)`, not a failure.
* A run may be retried after it failed halfway: before a step with an outside effect (submitting to a portal, sending an email), read the current entity and skip the step if its result is already recorded.
* Retries and timeouts are the handler's own code (`asyncio.timeout`, a loop with a limit). The runtime never retries a failed run; an engineer may retry it through `/runs`.
* A long handler checks `context.cancel_requested` (or calls `context.raise_if_cancel_requested()`) where stopping is safe. Wait for a moment with `await context.sleep_until(moment)`, never `asyncio.sleep` over minutes: a sleeping run holds no slot.
* A handler never waits for other runs. When it needs the result of another entity's handler, it subscribes to the fields that handler writes.
* No CPU-bound or blocking work in handlers: they run as coroutines inside the api. Heavy work is a separate service the handler calls through a client.
* Class arguments for special cases: `max_concurrent_runs=N` (a limit across all replicas, e.g. for a rate-limited portal), `cancel_previous_runs=True` (a new write cancels earlier unfinished runs for the entity: the latest write wins).

---

## Queries

A query is a question to the product that is answered, not stored: "which packs apply to this url", "what does this payer owe across its claims". Its handler reads through entity services and clients and returns the answer; nothing is written, so there is no run, no history and nothing to retry.

| The request                                         | Is                                                         |
| --------------------------------------------------- | ---------------------------------------------------------- |
| entities filtered by their fields                   | a route over the entity's `EntityService` (`find`, `get`)  |
| an answer worked out from entities or a client      | a query                                                    |
| a change, or an answer that must be kept or traced  | an entity with handlers ("a request for work is itself an entity") |

```python
# app/queries/payer_balance/query.py
from pydantic import BaseModel
from templum import Query


class PayerBalance(Query):
    payer_id: UUID


class Balance(BaseModel):
    owed_cents: int
    open_claims: int
```

```python
# app/queries/payer_balance/handler.py
from templum import AnyOf, EntityNotFound, EntityService, QueryContext, QueryHandler


class CountBalance(QueryHandler[PayerBalance, Balance]):
    def __init__(
        self, payers: EntityService[Payer], claims: EntityService[Claim]
    ) -> None:
        self.payers = payers
        self.claims = claims

    async def run(self, query: PayerBalance, context: QueryContext) -> Balance:
        await self.payers.get_existing(query.payer_id)
        unpaid = AnyOf(s for s in ClaimStatus if s is not ClaimStatus.PAID)
        open_claims = await self.claims.find(
            {"payer_id": query.payer_id, "status": unpaid}
        )
        return Balance(
            owed_cents=sum(c.amount_cents for c in open_claims),
            open_claims=len(open_claims),
        )
```

```python
# app/queries/payer_balance/router.py
Balances = Annotated[
    QueryService[PayerBalance, Balance],
    Depends(DependencyInjector.provide(QueryService[PayerBalance, Balance])),
]


@router.get("/payers/{payer_id}/balance")
async def payer_balance(
    payer_id: UUID, principal: CurrentPrincipal, payers: Payers, balances: Balances
) -> Balance:
    await _readable_payer(payers, payer_id, principal)
    return await balances.ask(PayerBalance(payer_id=payer_id), principal.as_author())
```

### Required

* One handler per query, in `app/queries/<query>/handler.py`; the query and its answer are models in `query.py`.
* The handler never writes: no `create`, `update_fields` or `delete`, no client call that changes something outside. A query that needs to write is an entity.
* It answers inside the request that asked it, so it is quick: no sleeping, no waiting for runs, no long client calls.
* Access stays in the router: it checks what the caller may read before asking, as for any read. The handler gets `context.author` for what depends on who asks, never to decide access.
* A missing thing is `raise EntityNotFound(...)` (404), as in routes.
* Routers get the query as `QueryService[Query, Result]` and ask it with `await service.ask(query, principal.as_author())`.

---

## Clients

A client is the only way a handler reaches the outside (a payer portal, an LLM, email). Before writing one, check the batteries (below): email is already there.

```text
app/clients/payer_portal/
├── base.py      # PayerPortal (ABC) and the models it returns; handlers depend on it
├── errors.py    # PayerPortalFailure: the only error the client raises
├── config.py    # PayerPortalConfig: url, credentials, timeout
├── http.py      # HttpPayerPortal: the real implementation
└── fake.py      # FakePayerPortal: in memory, for tests
```

### Required

* `base.py` holds the interface (an ABC) with typed models; handlers depend on it, never on the implementation.
* HTTP goes through `niquests` (an official SDK when one fits); never `httpx`, `requests` or `aiohttp`.
* One `niquests.AsyncSession` per client, created in its constructor and closed in `close()`, which the setup calls in `dispose`.
* Every request has the timeout from the client's config.
* The client raises only its own error: `niquests.RequestException`, a bad status and a response that does not parse all become `PayerPortalFailure`.
* Responses are validated at the boundary by private models (`_ClaimStatusReply`) and turned into the models of `base.py`; raw dicts never leave the client.
* No business logic and no retries: deciding what a failure means and whether to try again is the handler's job.
* `fake.py` holds an in-memory implementation used by tests, with the same behaviour on the cases tests need (a missing claim, a failure).
* The config is a `BaseModel` in `config.py`; nesting it in `app/config.py` is a new setting, so ask the engineer.

```python
# app/clients/payer_portal/http.py
import niquests
from pydantic import BaseModel, ValidationError

from app.clients.payer_portal.base import ClaimStatus, PayerPortal
from app.clients.payer_portal.config import PayerPortalConfig
from app.clients.payer_portal.errors import PayerPortalFailure


class _ClaimStatusReply(BaseModel):
    claimNumber: str
    state: str
    paidAmountCents: int | None = None


class HttpPayerPortal(PayerPortal):
    def __init__(self, config: PayerPortalConfig) -> None:
        self._config = config
        self._session = niquests.AsyncSession()
        self._session.headers["authorization"] = (
            f"Bearer {config.TOKEN.get_secret_value()}"
        )

    async def close(self) -> None:
        await self._session.close()

    async def claim_status(self, claim_number: str) -> ClaimStatus:
        try:
            response = await self._session.get(
                f"{self._config.URL}/claims/{claim_number}",
                timeout=self._config.TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            reply = _ClaimStatusReply.model_validate_json(response.content or b"")
        except (niquests.RequestException, ValidationError) as error:
            raise PayerPortalFailure(f"claim {claim_number}: {error}") from error
        return ClaimStatus(
            number=reply.claimNumber,
            paid=reply.state == "PAID",
            paid_amount_cents=reply.paidAmountCents,
        )
```

---

## Batteries

Ready-made parts in `templum.batteries`. Use them instead of writing the same thing; wiring them into the setup or settings is a framework change, so ask the engineer when one is missing.

| Battery                          | What                                                                                     |
| -------------------------------- | ---------------------------------------------------------------------------------------- |
| `templum.batteries.email`        | `BaseEmailSender`, `EmailMessage`, `SmtpEmailSender`, `FakeEmailSender` for tests          |
| `templum.batteries.files`        | `BaseFileStorage`: `LocalFileStorage`, `S3FileStorage`                                     |
| `templum.batteries.key_value`    | `BaseKeyValueStore`: `MemoryKeyValueStore`, `RedisKeyValueStore`                           |
| `templum.batteries.scheduling`   | `Schedule`: creates an entity on every cron slot                                           |
| `templum.batteries.users`        | users with passwords and roles, `RoleAccessPolicy`, `login_router`                         |
| `templum.batteries.jwt`          | `JwtAuthenticator`: callers signed in with an identity provider (Keycloak, Auth0, ...)     |
| `templum.batteries.webhooks`     | subscriptions of outside systems to writes, signed POSTs with retries, `webhook_router`    |
| `templum.batteries.postgres`     | `PostgresDatabase`, `PostgresRunOutputStore`                                               |
| `templum.batteries.health`       | `health_router`: `/health/live`, `/health/ready`                                           |
| `templum.batteries.observability`| `RunTracer`, `RunMetrics`, `QueueGauges` over OpenTelemetry                                |

---

## CLI commands

The CLI is how the api is served; `app/api.py` and `app/cli/` belong to the framework zone, and a change there needs the engineer.

### Required

* `app/api.py` declares the api as `TemplumAPI` from `templum.runtime.http`: the setup it builds, the routers (`ROUTERS`) and `fastapi_options`, a dict unpacked into `FastAPI(...)` as it is (`title`, `version`, `docs_url`, ...). The FastAPI app inside is open as `api.fastapi`: middleware, exception handlers and the rest go there, as on any FastAPI app; do not build another one; `lifespan`, `on_startup` and `on_shutdown` belong to `TemplumAPI` and are refused in `fastapi_options`. On startup each server process builds the setup of its own and initializes it; on shutdown it disposes it.
* `serve` comes from the runtime: `serve_commands("app.api:api")`, one command per server with the options of that server (`serve uvicorn`, `serve gunicorn`, `serve hypercorn`), its defaults read from the settings: `Config.UVICORN` (a `UvicornConfig` from `templum.runtime.http`, so `UVICORN__PORT` in the env or `.env`), passed as `serve_commands("app.api:api", uvicorn=lambda: Config().UVICORN)`, with a flag winning over it; gunicorn and hypercorn take `GunicornConfig` / `HypercornConfig` the same way; a server is installed with its extra (`templum[uvicorn]`, ...). Invalid settings end it with exit code `2`, an api that cannot be loaded with `1`.
* Any other command: one per module in `app/cli/`, listed in `app/cli/main.py`; it only validates its options, builds what it needs from `Config` and reports every failure as a clear message and an exit code.
* No business logic and no wiring in a command: what runs is decided by handlers, what exists by the setup.

---

## Wiring

`app/setups/local.py` creates everything, explicitly, as a `DependencySetup` from `templum.runtime.http`, in this order: the run service, the entity services, the clients, then the handlers of each entity, registered with its service, and the query services, each over its handler (`QueryService(CountBalance(self.payer_service, self.claim_service))`). Services exist before any handler, so handlers can take any service. Routers get what is listed in `INJECTABLE`: entity services as `EntityService[Entity]`, query services as `QueryService[Query, Result]`.

```python
class LocalSetup(DependencySetup):
    INJECTABLE = (EntityService[Payer], EntityService[Claim])

    def __init__(self, config: Config) -> None:
        database = MemoryDatabase()
        self.run_service = RunService(database, MemoryRunOutputStore())
        self.run_tracker = RunTracker(self.run_service)
        self.authenticator = StaticTokenAuthenticator(config.APP_AUTH_TOKEN)

        self.payer_service = EntityService(
            Repository(Payer, database, self.run_service)
        )
        self.claim_service = EntityService(
            Repository(Claim, database, self.run_service)
        )
        self.payer_portal = HttpPayerPortal(config.PAYER_PORTAL)

        self.claim_service.register_handlers(
            transactional_handler=CheckClaim(self.claim_service),
            background_handler=SubmitClaim(self.claim_service, self.payer_portal),
        )

    async def dispose(self) -> None:
        await self.payer_portal.close()
```

`app/routers.py` lists every router: `ROUTERS = [payer_router, claim_router]`. A service, handler or router that is not created, registered or listed does not exist.

---

## Tests

### Required

* Every handler has tests in `tests/domains/<entity>/test_<handler>.py`: build the entity services on `MemoryDatabase`, register only the handler under test, write the entity through its service, run `await run_service.run_until_queue_empty()`, then check the run (`run_service.get(run_id)`) and the entities it wrote. Cover the outcomes the handler has: done, skipped, failed, rejected.
* Every router has tests in `tests/domains/<entity>/test_router.py` through `TestClient(TemplumAPI(Config(...).build_setup, ROUTERS))`: request parsing, access (403, hidden as 404), nested paths, status codes. Do not re-test handlers there.
* Use the client fakes, never the real clients.
* `run_until_queue_empty()` also waits for runs sleeping in `sleep_until` for at most a second (`include_sleeps_up_to`): give handlers that poll a short interval in tests, through their constructor.

```python
@pytest.mark.asyncio
async def test_submit_claim_marks_it_submitted() -> None:
    database = MemoryDatabase()
    run_service = RunService(database, MemoryRunOutputStore())
    claims = EntityService(Repository(Claim, database, run_service))
    claims.register_handlers(background_handler=SubmitClaim(claims, FakePayerPortal()))

    written = await claims.create(
        Claim(payer_id=uuid4(), number="c-1", amount_cents=100),
        Author(user_id="test"),
        WriteOptions(),
    )
    await run_service.run_until_queue_empty()

    run = await run_service.get(written.runs[0].id)
    claim = await claims.get(written.item.id)
    assert run.status == RunStatus.DONE
    assert claim is not None and claim.status == ClaimStatus.SUBMITTED
    await run_service.stop()
```

---

## Logging

Use the standard `logging`, one logger per module. The api configures it with `configure_run_logging()` on startup, so every line written inside a run carries its `run_id` and `handler_class`: do not add them to messages.

```python
import logging

logger = logging.getLogger(__name__)

logger.info("submitted claim %s to %s", claim.number, payer.portal_code)
```

---

## Running

```bash
uv run {{project_name}} serve uvicorn --reload
```

In production: `UVICORN__HOST=0.0.0.0 UVICORN__WORKERS=4` with `serve uvicorn`, or the flags `serve uvicorn --host 0.0.0.0 --workers 4`; every worker is a replica that executes runs.

Besides the product's routers, the api serves `/runs`: `GET /runs?entity_id=`, `GET /runs/{id}`, `/tree`, `/progress`, `/stream`, `POST /runs/{id}/cancel`, `/retry`. A caller reaches only the runs that trace back to a write of their own (a run the caller may not read is answered as missing, queue metrics are refused); to let more through, for example an engineer who reads and retries anyone's runs, subclass `RunAccessPolicy` and pass it to `TemplumAPI(..., run_access=...)` in `app/api.py`. A write body is `{"data": ..., "options": {"delay": ..., "expires_in": ...}, "wait": seconds}`; with `wait` the response comes once the runs it started have finished.

The runtime currently keeps data in memory: it is lost on restart.
