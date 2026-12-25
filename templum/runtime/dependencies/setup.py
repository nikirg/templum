import logging
from collections.abc import AsyncGenerator, Iterable
from contextlib import asynccontextmanager
from functools import cached_property
from typing import TYPE_CHECKING, Self, cast

from templum.runtime.service import BaseService

if TYPE_CHECKING:
    from fastapi import FastAPI

logger = logging.getLogger("templum.dependencies")


class DependencySetup:
    """The one place where the dependencies of an app are created.

    A product creates them in its ``__init__`` as local variables, then
    registers each. They are initialized in the order of registration and
    disposed in the reverse order. An api runs with its setup::

        setup = AppSetup(config)
        api = FastAPI(lifespan=setup.lifespan)

    A command, a script or a test runs inside of it::

        async with AppSetup(config) as setup:
            await setup.get(ReportService).build()
    """

    # Created on first use, so that a product's __init__ has no super() to call.
    @cached_property
    def _dependencies(self) -> dict[type, BaseService]:
        return {}

    def register(self, dependency: BaseService, as_type: type | None = None) -> None:
        """Make the dependency available under its own class, or under
        ``as_type``: the interface it implements."""
        key = as_type or type(dependency)
        if not isinstance(dependency, key):
            raise TypeError(f"{type(dependency).__name__} is not a {key.__name__}")
        if key in self._dependencies:
            raise ValueError(f"{key.__name__} is already registered")
        self._dependencies[key] = dependency

    def get[T](self, dependency_type: type[T]) -> T:
        dependency = self._dependencies.get(dependency_type)
        if dependency is None:
            raise LookupError(
                f"{dependency_type.__name__} is not registered in {type(self).__name__}"
            )
        return cast(T, dependency)

    async def init(self) -> None:
        """Initialize everything; when one fails, dispose those already
        initialized and raise its error."""
        initialized: list[BaseService] = []
        try:
            for dependency in self._dependencies.values():
                await dependency.init()
                initialized.append(dependency)
        except BaseException:
            await _dispose(reversed(initialized))
            raise

    async def dispose(self) -> None:
        """Dispose everything, also when some of it fails."""
        errors = await _dispose(reversed(self._dependencies.values()))
        if errors:
            raise ExceptionGroup("disposing dependencies failed", errors)

    async def __aenter__(self) -> Self:
        await self.init()
        return self

    async def __aexit__(self, *error: object) -> None:
        await self.dispose()

    @asynccontextmanager
    async def lifespan(self, app: "FastAPI") -> AsyncGenerator[None]:
        """Everything is initialized when the api starts and disposed when it
        stops; between them routes get it through ``DependencyInjector``."""
        async with self:
            app.state.dependency_setup = self
            yield


async def _dispose(dependencies: Iterable[BaseService]) -> list[Exception]:
    errors: list[Exception] = []
    for dependency in dependencies:
        try:
            await dependency.dispose()
        except Exception as error:
            logger.exception("disposing %s failed", type(dependency).__name__)
            errors.append(error)
    return errors
