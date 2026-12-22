from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import asynccontextmanager
from typing import Any

from fastapi import APIRouter, FastAPI
from starlette.types import Receive, Scope, Send

from templum.runtime.entities.retention_loop import RetentionLoop
from templum.runtime.http.dependencies import DependencyInjector, DependencySetup
from templum.runtime.http.errors import install_error_handlers
from templum.runtime.http.run_routes import run_router
from templum.runtime.runs.access import RunAccessPolicy
from templum.runtime.runs.metrics import configure_run_logging

# Starlette takes either a lifespan or startup and shutdown handlers.
OPTIONS_OWNED_BY_THE_API = frozenset({"lifespan", "on_startup", "on_shutdown"})


class TemplumAPI:
    """The HTTP api of a product: its routers and ``/runs``, an ASGI app any
    server can serve (see ``serve_commands``).

    ``fastapi`` is the FastAPI app inside, open to the product: middleware,
    exception handlers and the rest are added to it as to any FastAPI app.
    Its lifespan is the api's: on startup it builds the setup, initializes
    it, executes the handlers registered with its services, at most
    ``replica_concurrency`` runs at a time, and deletes what has expired
    (``retention_loop``); on shutdown it stops and disposes it. So every worker of a server has a setup of its own.

    ``run_access`` decides who reaches which runs through ``/runs``; by
    default a caller reaches only the runs started by their own writes.
    """

    def __init__(
        self,
        build_setup: Callable[[], DependencySetup],
        routers: Sequence[APIRouter],
        *,
        replica_concurrency: int = 10,
        run_access: RunAccessPolicy | None = None,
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
            configure_run_logging()
            setup = build_setup()
            await setup.init()
            try:
                DependencyInjector(setup).inject(app)
                retention_loop = setup.retention_loop or RetentionLoop(
                    setup.run_service
                )
                await setup.run_service.start(replica_concurrency)
                retention_loop.start()
                try:
                    yield
                finally:
                    await retention_loop.stop()
                    await setup.run_service.stop()
            finally:
                await setup.dispose()

        self.fastapi = FastAPI(lifespan=lifespan, **fastapi_options)
        self.fastapi.state.run_access = run_access or RunAccessPolicy()
        install_error_handlers(self.fastapi)
        self.fastapi.include_router(run_router)
        for router in routers:
            self.fastapi.include_router(router)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self.fastapi(scope, receive, send)
