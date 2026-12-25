## Naming Conventions

| Item                | Convention                           | Example                           |
| ------------------- | ------------------------------------ | --------------------------------- |
| Classes             | `PascalCase`                         | `OrderService`, `OrderRepository` |
| Functions / methods | `snake_case`                         | `create_order`, `get_order`       |
| Files / modules     | `snake_case`                         | `router.py`, `repository.py`      |
| Private attrs       | `_leading_underscore`                | `self._repository`                |
| Constants           | `UPPER_SNAKE_CASE`                   | `MAX_BATCH_SIZE`                  |
| Env vars            | `UPPER_SNAKE_CASE` / `NESTED__FIELD` | `APP_PORT`, `REDIS__URL`          |

Additional defaults:

* Name interfaces `Base<Role>` and keep them in `base.py`: `BaseNotifier`, `BaseRepository`.
* Name implementations by backend or strategy: `RedisRepository`, `S3BlobStore`, `WebhookNotifier`.
* Avoid vague names such as `Manager`, `Helper`, `Utils`, `Common`.
* Prefer domain language over generic technical placeholders.

---

## Type Hints

Use modern Python typing consistently.

```python
class BaseStore[K, V](ABC):
    async def get(self, key: K) -> V | None: ...


async def get_order(order_id: UUID) -> Order | None: ...
```

Rules:

* All public functions and methods must have argument and return type annotations.
* Avoid `Any` unless it is unavoidable at a boundary.
* Prefer concrete models, protocols, or interfaces over loosely shaped mappings.

---

## Async vs Sync

Use `async` when a function:

* directly performs I/O;
* or orchestrates async dependencies and must `await` them.

Keep pure logic synchronous.

```python
async def get_order(self, order_id: UUID) -> Order | None:
    return await self._repository.get(order_id)


def _build_not_found_message(self, order_id: UUID) -> str:
    return f"Order {order_id} not found"
```

Do not mark a function `async` only because it is called from async code.

---

## Logging

The logger is named in the project guide above.

Rules:

* Log facts, not commentary.
* Never log secrets or raw credentials.
* Prefer structured, parameterized logs over string concatenation.
* Use `print()` only for short-lived local debugging, not committed application behavior.
