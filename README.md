# Templum

[![PyPI version](https://img.shields.io/pypi/v/templum)](https://pypi.org/project/templum/)
[![PyPI downloads](https://img.shields.io/pypi/dm/templum)](https://pypi.org/project/templum/)

Templum generates the core of a product and gives it a runtime to run on.

A product core is **entities** served over HTTP and **handlers** that react when an entity is written. You write the entities, the handlers, the routers and the clients to the outside world. The runtime does everything else: storage, transactions, a queue of handler runs with their progress, cancel and retry, access checks, the `/runs` api, serving.

```text
POST /orders
        │
        ▼
┌───────────────┐  same transaction  ┌────────────────────────────┐
│  order saved  │ ─────────────────▶ │ CheckOrder (transactional) │ ──▶ 422, nothing saved
└───────────────┘                    └────────────────────────────┘
        │ commit
        ▼
┌────────────────────────────┐  hands the order to the carrier,
│  ShipOrder (background)    │  tracks the parcel, writes its status on the order;
└────────────────────────────┘  its writes start the next handlers
        │
        ▼
GET /orders/{order_id}  →  the order + how its handlers are doing
```

The layout is made for an AI agent writing the code and an engineer reviewing it: a feature is one of a few kinds of change in known folders, every project ships a `CLAUDE.md` with the rules, and CI flags a change outside those folders.

## Quick start

```bash
uvx templum web shop
cd shop
uv run shop serve uvicorn --reload
```

The api is on `http://localhost:8000`, its docs on `/docs`. The project starts empty: no entities yet, only `/runs`. The rest of this page builds one feature in it: orders shipped through a carrier. The responses shown are from a real run of that code.

## A feature, step by step

### 1. The entity

`app/domains/order/entity.py`: what is stored. Ids, timestamps and who wrote it (`created_by`, `updated_by`) are added by the runtime.

```python
class OrderStatus(StrEnum):
    NEW = "new"
    SHIPPED = "shipped"
    DELIVERED = "delivered"


class Order(DomainEntity):
    customer_email: str
    sku: str
    quantity: int
    status: OrderStatus = OrderStatus.NEW
    tracking_number: str | None = None
```

### 2. The handlers

All business logic lives in handlers. An entity has at most two.

A **transactional** handler runs inside the write. If it raises `WriteRejected`, nothing is saved and the client gets 422:

```python
class CheckOrder(TransactionalEntityHandler[Order, None], on_created=True):
    async def run(self, entity_snapshot: Order, context: RunContext) -> None:
        if entity_snapshot.quantity <= 0:
            raise WriteRejected("the quantity must be positive")
```

A **background** handler runs after the commit, as a `Run` in the queue. It may take minutes, sleep, report progress, and write entities:

```python
class ShipOrder(EntityHandler[Order, OrderShipped], on_created=True):
    def __init__(self, orders: EntityService[Order], carrier: Carrier) -> None:
        self.orders = orders
        self.carrier = carrier  # a client: app/clients/carrier/

    async def run(self, entity_snapshot: Order, context: RunContext) -> OrderShipped:
        order = entity_snapshot
        with context.progress.step("ship", "Hand the order to the carrier"):
            tracking = await self.carrier.create_shipment(
                order.sku, order.quantity, order.customer_email
            )
        await self.orders.update_fields(
            order.id,
            {"status": OrderStatus.SHIPPED, "tracking_number": tracking},
            context.author,
        )
        checks = 0
        while True:
            # Sleeping frees the slot: other runs execute meanwhile.
            await context.sleep_until(utc_now() + timedelta(seconds=2))
            checks += 1
            with context.progress.step("track", f"Ask the carrier, check {checks}"):
                status = await self.carrier.get_status(tracking)
            if status == ShipmentStatus.DELIVERED:
                break
        await self.orders.update_fields(
            order.id, {"status": OrderStatus.DELIVERED}, context.author
        )
        return OrderShipped(tracking_number=tracking, checks=checks)
```

`on_created=True`, `on_updated=(Order.status,)` or `on_deleted=True` say which writes start a handler. `ty` checks the field names.

### 3. The router

`app/domains/order/router.py`: plain FastAPI. Routers only translate HTTP and call `EntityService`. A product writes no services of its own.

```python
router = APIRouter(prefix="/orders", tags=["orders"])

Orders = Annotated[
    EntityService[Order], Depends(DependencyInjector.provide(EntityService[Order]))
]
Runs = Annotated[RunTracker, Depends(DependencyInjector.provide(RunTracker))]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_order(
    body: WriteRequest[OrderCreate],
    principal: CurrentPrincipal,
    orders: Orders,
    runs: Runs,
) -> EntityWriteResponse[Order]:
    order = Order(**body.data.model_dump())
    written = await orders.create(order, principal.as_author(), body.options)
    return EntityWriteResponse(
        item=written.item, runs=await runs.wait(written.runs, body.wait)
    )


@router.get("/{order_id}")
async def read_order(
    order_id: UUID, principal: CurrentPrincipal, orders: Orders, runs: Runs
) -> EntityResponse[Order]:
    order = await orders.get_existing(order_id)
    return EntityResponse(item=order, processing=await runs.processing(order))
```

### 4. The wiring

Everything is created explicitly, in one place. `app/setups/local.py`:

```python
class LocalSetup(DependencySetup):
    INJECTABLE = (EntityService[Order],)  # what routers can get

    def __init__(self, config: Config) -> None:
        database = MemoryDatabase()
        self.run_service = RunService(database, MemoryRunOutputStore())
        self.run_tracker = RunTracker(self.run_service)
        self.authenticator = StaticTokenAuthenticator(config.APP_AUTH_TOKEN)

        self.order_service = EntityService(
            Repository(Order, database, self.run_service)
        )

        self.order_service.register_handlers(
            transactional_handler=CheckOrder(),
            background_handler=ShipOrder(
                self.order_service, HttpCarrier(config.CARRIER)
            ),
        )
```

`app/routers.py`:

```python
ROUTERS: list[APIRouter] = [order_router]
```

### 5. Try it

```bash
curl -X POST localhost:8000/orders -H 'content-type: application/json' \
  -d '{"data": {"customer_email": "ann@example.com", "sku": "MUG-01", "quantity": 2}}'
```

```jsonc
{
  "item": { "id": "4bb47b10-…", "sku": "MUG-01", "quantity": 2, "status": "new", "tracking_number": null, … },
  "runs": [
    { "handler_class": "CheckOrder", "status": "done",   … },
    { "handler_class": "ShipOrder",  "status": "queued", … }
  ]
}
```

An order `CheckOrder` refuses is never saved:

```bash
curl -X POST localhost:8000/orders -H 'content-type: application/json' \
  -d '{"data": {"customer_email": "bo@example.com", "sku": "MUG-01", "quantity": 0}}'
# 422 {"detail": "the quantity must be positive"}
```

A few seconds later, the order carries what `ShipOrder` wrote and how its handlers are doing:

```jsonc
// GET /orders/4bb47b10-…
{
  "item": {
    "status": "delivered",
    "tracking_number": "TRK-00001",
    "updated_by": { "run_id": "aed8de64-…", "handler_class": "ShipOrder" },
    …
  },
  "processing": {
    "status": "done",
    "handlers": {
      "CheckOrder": { "status": "done", "last_run_id": "f7ee387c-…" },
      "ShipOrder":  { "status": "done", "last_run_id": "aed8de64-…" }
    }
  }
}
```

and the run shows each step it went through:

```text
GET /runs/aed8de64-…/progress
  ship   Hand the order to the carrier   done
  track  Ask the carrier, check 1        done
  track  Ask the carrier, check 2        done
GET /runs/aed8de64-…
  status: done   result: {"tracking_number": "TRK-00001", "checks": 2}
```

A client that needs the result right away sends `"wait": 5`, and the response comes once the runs the write started have finished.

## The project

```text
shop/
├── app/
│   ├── domains/<entity>/          ◀ feature zone: what an agent changes
│   │   ├── entity.py
│   │   ├── schemas.py             request bodies
│   │   ├── router.py
│   │   ├── access.py              who may read and write it (optional)
│   │   └── handlers/<handler>.py
│   ├── clients/<client>/          ◀ adapters to the outside: base.py, <impl>.py, fake.py
│   ├── setups/local.py            ◀ wiring
│   ├── routers.py                 ◀ the list of routers
│   ├── api.py                     the api: FastAPI options, middleware
│   ├── config.py                  settings
│   └── cli/main.py                commands, `serve` among them
├── tests/                         ◀
├── scripts/check_feature_paths.py fails CI when a change leaves the feature zone
├── Dockerfile
└── CLAUDE.md                      the kinds of change and their rules
```

`◀` marks the **feature zone**. A feature only touches these paths. Everything else is the **framework zone**: a change there is not wrong, but CI flags it for an engineer to review.

## The api and serving

`app/api.py` declares the api. The FastAPI app inside is open as `api.fastapi`:

```python
config = Config()

api = TemplumAPI(
    config.build_setup,
    ROUTERS,
    replica_concurrency=config.APP_REPLICA_CONCURRENCY,  # runs at once per process
    fastapi_options={"title": config.APP_NAME, "root_path": "/shop"},
)
api.fastapi.add_middleware(CORSMiddleware, allow_origins=["*"])
```

`serve` has one command per server, each with that server's own options:

```bash
shop serve uvicorn --reload                              # development
shop serve uvicorn --host 0.0.0.0 --workers 4
shop serve gunicorn --bind 0.0.0.0:8000 --workers 4     # templum[gunicorn]
shop serve hypercorn --bind 0.0.0.0:8000                # templum[hypercorn]
```

Server options are also settings. `Config.UVICORN` is a `UvicornConfig`, so they come from the env or `.env` like everything else, and a flag on the command line wins:

| Setting                          | Default      | Meaning                                    |
| -------------------------------- | ------------ | ------------------------------------------ |
| `UVICORN__HOST`, `UVICORN__PORT` | `127.0.0.1`, `8000` | where `serve uvicorn` listens       |
| `UVICORN__WORKERS`               | `1`          | processes; each one is a replica that runs handlers |
| `APP_AUTH_TOKEN`                 | none         | bearer token the api requires              |
| `APP_REPLICA_CONCURRENCY`        | `10`         | runs a process executes at once            |

```bash
docker build -t shop . && docker run -p 8000:8000 shop   # the image sets UVICORN__HOST=0.0.0.0
```

## What the runtime gives

| From                    | What                                                                                     |
| ----------------------- | ---------------------------------------------------------------------------------------- |
| `templum`               | `DomainEntity`, `EntityService`, `Repository`, handlers, `RunContext`, `RunService`, `AccessPolicy`, `RunAccessPolicy`, `BaseWriteHook`, `BaseRunObserver`, references (`Ref`, `OwnedBy`, `Refs`), matches (`AnyOf`, `Has`), errors |
| `templum.runtime.http`  | `TemplumAPI`, `serve_commands`, `UvicornConfig`…, `DependencySetup`, `DependencyInjector`, `CurrentPrincipal`, `WriteRequest`, `EntityResponse`, `RunTracker` |
| `templum.batteries.scheduling` | `Schedule`, `Cron`, handlers `CheckSchedulePayload`, `RunSchedule`                |
| `templum.batteries.files`      | `BaseFileStorage`, `LocalFileStorage`, `S3FileStorage`                                |
| `templum.batteries.users`      | `User`, `ApiToken`, `UserService`, `RoleAccessPolicy`; `BearerTokenAuthenticator`, `login_router` in its `authentication`, `router` modules (list `UserService` in `INJECTABLE`) |
| `templum.batteries.key_value`  | `BaseKeyValueStore`, `MemoryKeyValueStore`, `RedisKeyValueStore` (extra `templum[redis]`), `KeyValueRunOutputStore` |
| `templum.batteries.health`     | `health_router` (`/health/live`, `/health/ready`), `HealthChecks`, `DatabaseHealthCheck`, `KeyValueHealthCheck` |
| `templum.batteries.observability` | `RunTracer`, `RunMetrics`, `QueueGauges` over OpenTelemetry (extra `templum[opentelemetry]`) |
| `templum.batteries.jwt`        | `JwtAuthenticator`, `JwtConfig`: tokens of an identity provider checked by its JWKS (extra `templum[jwt]`) |
| `templum.batteries.email`      | `BaseEmailSender`, `EmailMessage`, `SmtpEmailSender`, `FakeEmailSender`                 |
| `templum.batteries.webhooks`   | subscriptions to writes of entities, signed POSTs (Standard Webhooks) with retries, ready-made `webhook_router` (extra `templum[webhooks]`) |
| `templum.batteries.postgres`   | `PostgresDatabase`, `PostgresRunOutputStore`, `PostgresConfig` (extra `templum[postgres]`) |

Entities refer to each other by fields: `payer_id: Ref[Payer]` names an existing payer, `bill_id: OwnedBy[Bill]` goes with its bill, `bill_ids: Refs[Bill]` lists several. Both databases enforce them at commit (`ReferenceViolation`, answered 422); in Postgres each is a column of its own with an index and a foreign key, added `NOT VALID`, so rows written before are left as they are. `count(where)` and `count_by(field, where)` count in the database, and `where` takes `AnyOf([...])` and `Has(x)`.

The generated setup keeps data in memory: it is lost on restart. To keep it, use the Postgres battery in the setup: `PostgresDatabase(config.POSTGRES)` and `PostgresRunOutputStore(database)`, connected in the setup's `init` and closed in its `dispose`.

## `empty` projects

For a plain CLI tool, without the runtime:

```bash
uvx templum empty my-tool
cd my-tool
uv run my-tool hello --name Claude
```

```text
my-tool/
├── app/
│   ├── config.py      settings
│   └── cli/
│       ├── main.py    every command listed
│       └── hello.py   one command per module
└── CLAUDE.md
```

## The generator

| Command                | Generates                                 |
| ---------------------- | ----------------------------------------- |
| `templum web <name>`   | a product core: runtime, api, CLI, CI     |
| `templum empty <name>` | a CLI tool                                |

| Flag                 | Default | Meaning                          |
| -------------------- | ------- | -------------------------------- |
| `--output-dir`, `-o` | `.`     | where the project folder is made |
| `--python`, `-p`     | `3.13`  | minimum Python version           |

`uv tool install templum` keeps `templum` as a command. A generated project depends on the runtime of the generator's minor version (`templum[web,uvicorn]~=0.3.1`).

The generated `CLAUDE.md` is assembled from fragments in [`templum/templates/_docs`](templum/templates/_docs): the architecture of the project kind plus shared conventions (code style, tooling, testing, definition of done). Each rule lives in one file.

## License

MIT — see [LICENSE](LICENSE).
