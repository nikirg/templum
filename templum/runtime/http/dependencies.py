from collections.abc import Callable
from typing import cast

from fastapi import FastAPI, Request

from templum.runtime.dependencies.setup import DependencySetup


class DependencyInjector:
    """Gives routes what the setup of the running api has registered."""

    @staticmethod
    def inject(setup: DependencySetup, app: FastAPI) -> None:
        app.state.dependency_setup = setup

    @staticmethod
    def provide[T](dependency_type: type[T]) -> Callable[[Request], T]:
        """For ``Depends``: the dependency registered under this type."""

        def load(request: Request) -> T:
            setup = cast(DependencySetup, request.app.state.dependency_setup)
            return setup.get(dependency_type)

        return load
