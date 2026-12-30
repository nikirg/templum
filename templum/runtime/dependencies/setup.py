import logging
from collections.abc import AsyncGenerator, Iterable
from contextlib import asynccontextmanager
from functools import cached_property
from typing import TYPE_CHECKING, Any, Self, cast, get_origin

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

    A generic service is told apart by what it is made of: one created as
    ``TaskService[IndexDocument](...)`` is registered, and got, as
    ``TaskService[IndexDocument]``; no class of its own is needed.
    """

    # Created on first use, so that a product's __init__ has no super() to call.
    @cached_property
    def _dependencies(self) -> dict[Any, BaseService]:
        return {}

    def register(self, dependency: BaseService, as_type: type | None = None) -> None:
        """Make the dependency available under its own class, or under
        ``as_type``: the interface it implements. A generic one created with
        its parameters, ``TaskService[IndexDocument](...)``, is available under
        that, ``TaskService[IndexDocument]``."""
        key = as_type or known_type(dependency)
        if not isinstance(dependency, get_origin(key) or key):
            raise TypeError(
                f"{type_name(known_type(dependency))} is not a {type_name(key)}"
            )
        if key in self._dependencies:
            raise ValueError(f"{type_name(key)} is already registered")
        self._dependencies[key] = dependency

    def get[T](self, dependency_type: type[T]) -> T:
        """Asked by its class, a generic one registered with its parameters is
        found too, when it is the only one of that class: ``UserService`` gives
        the ``UserService[Employee]`` of the setup."""
        dependency = self._dependencies.get(dependency_type)
        if dependency is None and get_origin(dependency_type) is None:
            made_of = [
                found
                for key, found in self._dependencies.items()
                if get_origin(key) is dependency_type
            ]
            if len(made_of) > 1:
                raise LookupError(
                    f"{type_name(dependency_type)} is registered "
                    f"{len(made_of)} times: ask for it with its parameters"
                )
            dependency = made_of[0] if made_of else None
        if dependency is None:
            raise LookupError(
                f"{type_name(dependency_type)} is not registered in {type(self).__name__}"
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


def known_type(dependency: object) -> Any:
    """The type a dependency is known by: ``TaskService[IndexDocument]`` for one
    created so, which Python remembers in ``__orig_class__``; else its class."""
    return getattr(dependency, "__orig_class__", type(dependency))


def type_name(key: Any) -> str:
    """``TaskService[IndexDocument]`` rather than the path of every module."""
    origin = get_origin(key)
    if origin is None:
        return getattr(key, "__name__", repr(key))
    arguments = ", ".join(
        type_name(argument) for argument in getattr(key, "__args__", ())
    )
    return f"{origin.__name__}[{arguments}]"


async def _dispose(dependencies: Iterable[BaseService]) -> list[Exception]:
    errors: list[Exception] = []
    for dependency in dependencies:
        try:
            await dependency.dispose()
        except Exception as error:
            logger.exception("disposing %s failed", type_name(known_type(dependency)))
            errors.append(error)
    return errors
