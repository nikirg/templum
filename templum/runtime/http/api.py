from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, FastAPI
from starlette.types import Receive, Scope, Send

from templum.runtime.dependencies.setup import DependencySetup
from templum.runtime.http.dependencies import DependencyInjector

# Starlette takes either a lifespan or startup and shutdown handlers.
OPTIONS_OWNED_BY_THE_API = frozenset({"lifespan", "on_startup", "on_shutdown"})


class TemplumAPI:
    """The HTTP api of a product: its routers over its setup, an ASGI app any
    server can serve (see ``serve_commands``).

    ``fastapi`` is the FastAPI app inside, open to the product: middleware,
    exception handlers and the rest are added to it as to any FastAPI app.
    Its lifespan is the api's: on startup it builds and initializes the setup,
    on shutdown it disposes it. So every worker of a server has a setup of
    its own.
    """

    def __init__(
        self,
        build_setup: Callable[[], DependencySetup],
        routers: Sequence[APIRouter],
        *,
        fastapi_options: dict[str, Any] | None = None,
    ) -> None:
        """``fastapi_options`` go to ``FastAPI(...)`` as they are (``title``,
        ``version``, ``docs_url``, ``root_path``, ...), except the lifespan
        and its predecessors, which the api owns."""
        fastapi_options = fastapi_options or {}
        if owned := sorted(OPTIONS_OWNED_BY_THE_API & fastapi_options.keys()):
            raise ValueError(
                f"fastapi_options cannot set {', '.join(owned)}: "
                "the lifespan belongs to TemplumAPI"
            )

        @asynccontextmanager
        async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
            setup = build_setup()
            await setup.init()
            try:
                DependencyInjector.inject(setup, app)
                yield
            finally:
                await setup.dispose()

        self.fastapi = FastAPI(lifespan=lifespan, **fastapi_options)
        for router in routers:
            self.fastapi.include_router(router)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.fastapi(scope, receive, send)
