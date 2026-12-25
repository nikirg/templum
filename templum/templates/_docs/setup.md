## Setup

```python
class AppSetup(DependencySetup):
    """Creates everything the app is made of, then registers it."""

    def __init__(self, config: Config) -> None:
        pool = PostgresPool(config.POSTGRES)
{% if kind == 'web' %}        token_verifier = StaticTokenVerifier(
            config.APP_AUTH_TOKEN, TokenClaims(user_id=config.APP_USER_ID)
        )
        {% endif %}{% if kind != 'web' %}        {% endif %}document_service = DocumentService(pool)
{% if kind == 'web' %}        postgres_health_check = PostgresHealthCheck(pool)
        health_checks = HealthChecks([postgres_health_check])
{% endif %}
        self.register(pool)
{% if kind == 'web' %}        self.register(token_verifier, as_type=BaseTokenVerifier)
{% endif %}        self.register(document_service)
{% if kind == 'web' %}        self.register(health_checks)
{% endif %}```

* The only place where services and resources are created.
* First create each object as a variable of its own, then use it: never create one inside the arguments of another call, repositories included. Then register each. `register` returns nothing. Keep nothing on `self`.
* Register in the order of creation: `init` goes in this order, `dispose` in the reverse one.
* `as_type` registers an implementation under its contract.
* `SchedulerService` is registered last.
{% if kind == 'web' %}* The api runs with the setup: `setup = AppSetup(config)`, then `FastAPI(lifespan=setup.lifespan)`. The setup is created at import, so its `__init__` must not start or connect anything.{% else %}* A command runs inside of the setup: `async with AppSetup(config) as setup:`. Everything is started before it and stopped after it.{% endif %}
