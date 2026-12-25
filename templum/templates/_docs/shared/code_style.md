## Naming Conventions

| Item                | Convention                           | Example                           |
| ------------------- | ------------------------------------ | --------------------------------- |
| Classes             | `PascalCase`                         | `OrderService`, `OrderRepository` |
| Functions / methods | `snake_case`                         | `create_order`, `get_order`       |
| Files / modules     | `snake_case`                         | `service.py`, `_repository.py`    |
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
* No `Annotated`{% if kind == 'web' %}: FastAPI and typer parameters are written as defaults, `limit: int = Query(50, ge=1)`, `name: str = typer.Option(..., help="...")`{% elif kind == 'cli' %}: typer parameters are written as defaults, `name: str = typer.Option(..., help="...")`{% endif %}.
* Avoid `Any` unless it is unavoidable at a boundary.
* Prefer concrete models, protocols, or interfaces over loosely shaped mappings.

---

## Text Templates

A long text with places to fill in (a letter, a prompt, a query, a report) is a private constant at the top of the class that uses it. The method only fills it in.

```python
class InvitationSender:
    _LETTER: Final = """
    Hello, {name}!
    {inviter} invites you to {team}: {link}
    """

    async def send(self, invitation: Invitation) -> None:
        text = self._LETTER.format(
            name=invitation.name,
            inviter=invitation.inviter,
            team=invitation.team,
            link=invitation.link,
        )
        await self._email.send(invitation.email, text)
```

* The whole text is seen at once, with named places: never build it from pieces inside a method.
* Used outside of a class → a private constant of the module.
* A short f-string, such as a log line or an error, stays where it is. So does a text with nothing to fill in.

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
