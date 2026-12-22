from abc import ABC
from collections.abc import Callable
from typing import Annotated, cast, get_args, get_origin

from fastapi import Depends, FastAPI, Request

from templum.runtime.entities.access import Principal
from templum.runtime.entities.retention_loop import RetentionLoop
from templum.runtime.entities.service import EntityService
from templum.runtime.http.authentication.base import BaseAuthenticator
from templum.runtime.http.run_tracker import RunTracker
from templum.runtime.queries.query import QueryService
from templum.runtime.runs.service import RunService


class DependencySetup(ABC):
    """Base class for defining dependencies and their lifecycle.

    A setup creates everything the app runs on: the run service, the entity
    services (registering their handlers), the services routers get
    (``INJECTABLE``, an entity service as ``EntityService[Entity]``, a query
    service as ``QueryService[Query, Result]``), and who
    the caller is. ``BaseAuthenticator``, ``RunTracker`` and ``RunService`` are
    injectable in every setup. ``retention_loop``: how expired entities and
    finished runs are deleted; without it, by a ``RetentionLoop`` with its
    defaults (finished runs are kept).
    """

    INJECTABLE: tuple[type, ...] = ()

    run_service: RunService
    run_tracker: RunTracker
    authenticator: BaseAuthenticator
    retention_loop: RetentionLoop | None = None

    async def init(self) -> None:
        pass

    async def dispose(self) -> None:
        pass


class DependencyInjector:
    """DI engine: builds a registry from a Setup and provides dependencies to routes."""

    def __init__(self, setup: DependencySetup) -> None:
        self._setup = setup
        self._registry: dict[object, object] = {
            t: _find_in_setup(setup, t)
            for t in (*setup.INJECTABLE, BaseAuthenticator, RunTracker, RunService)
        }

    def inject(self, app: FastAPI) -> None:
        app.state.deps = self

    @staticmethod
    def load(request: Request) -> "DependencyInjector":
        return cast(DependencyInjector, request.app.state.deps)

    @classmethod
    def provide[T](cls, service_type: type[T]) -> Callable[[Request], T]:
        def _load(request: Request) -> T:
            injector = DependencyInjector.load(request)
            service = injector._registry.get(service_type)
            if service is None:
                raise RuntimeError(
                    f"{service_type.__name__} not found in setup container. "
                    "Did you register it via INJECTABLE?"
                )
            return cast(T, service)

        return _load

    async def init(self) -> None:
        await self._setup.init()

    async def dispose(self) -> None:
        await self._setup.dispose()


def _find_in_setup(setup: DependencySetup, service_type: type) -> object:
    if get_origin(service_type) is EntityService:
        [entity_type] = get_args(service_type)
        found = (
            value
            for value in vars(setup).values()
            if isinstance(value, EntityService) and value.entity_type is entity_type
        )
    elif get_origin(service_type) is QueryService:
        query_type = get_args(service_type)[0]
        found = (
            value
            for value in vars(setup).values()
            if isinstance(value, QueryService) and value.query_type is query_type
        )
    else:
        found = (v for v in vars(setup).values() if isinstance(v, service_type))
    service = next(found, None)
    if service is None:
        raise RuntimeError(f"{type(setup).__name__} has no {service_type}")
    return service


async def current_principal(
    request: Request,
    authenticator: Annotated[
        BaseAuthenticator, Depends(DependencyInjector.provide(BaseAuthenticator))
    ],
) -> Principal:
    return await authenticator.authenticate(request)


CurrentPrincipal = Annotated[Principal, Depends(current_principal)]
"""The caller of the request, as the setup's ``BaseAuthenticator`` sees it."""
