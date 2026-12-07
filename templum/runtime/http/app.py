from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import uvicorn
from fastapi import APIRouter, FastAPI

from templum.runtime.http.dependencies import DependencyInjector, DependencySetup
from templum.runtime.http.errors import install_error_handlers
from templum.runtime.http.run_routes import run_router


class SetupFailed(Exception):
    """The setup could not start: building or initializing it failed (a
    client without credentials, a database that does not answer)."""


def create_api(
    setup: DependencySetup,
    routers: list[APIRouter],
    *,
    title: str = "api",
    replica_concurrency: int = 10,
) -> FastAPI:
    """The api of a product: its routers and ``/runs``, with the setup's
    objects injectable. While it serves, it executes the handlers registered
    with the setup's services, at most ``replica_concurrency`` runs at a time.
    It does not initialize the setup: ``run_api`` does, around serving."""

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await setup.run_service.start(replica_concurrency)
        yield
        await setup.run_service.stop()

    api = FastAPI(lifespan=lifespan, title=title)
    DependencyInjector(setup).inject(api)
    install_error_handlers(api)
    api.include_router(run_router(setup.run_service, setup.authenticator))
    for router in routers:
        api.include_router(router)
    return api


async def run_api(
    build_setup: Callable[[], DependencySetup],
    routers: list[APIRouter],
    *,
    title: str,
    host: str,
    port: int,
    replica_concurrency: int,
) -> None:
    """Build and initialize the setup, serve the api until the process is
    stopped, then dispose the setup. Raises ``SetupFailed`` when building or
    initializing the setup fails."""
    try:
        setup = build_setup()
    except Exception as error:
        raise SetupFailed(f"the setup cannot be built: {error}") from error
    try:
        await setup.init()
    except Exception as error:
        raise SetupFailed(
            f"{type(setup).__name__} failed to initialize: {error}"
        ) from error
    try:
        api = create_api(
            setup, routers, title=title, replica_concurrency=replica_concurrency
        )
        server = uvicorn.Server(
            uvicorn.Config(api, host=host, port=port, log_config=None)
        )
        await server.serve()
    finally:
        await setup.dispose()
