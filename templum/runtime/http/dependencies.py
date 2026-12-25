from collections.abc import Callable

from fastapi import Request

from templum.runtime.dependencies.setup import DependencySetup


class DependencyInjector:
    """Gives routes what the setup of the running api has registered."""

    @staticmethod
    def provide[T](dependency_type: type[T]) -> Callable[[Request], T]:
        """For ``Depends``: the dependency registered under this type."""

        def load(request: Request) -> T:
            setup: DependencySetup | None = getattr(
                request.app.state, "dependency_setup", None
            )
            if setup is None:
                raise RuntimeError(
                    "the api runs without a setup: "
                    "create it as FastAPI(lifespan=setup.lifespan)"
                )
            return setup.get(dependency_type)

        return load
