from collections.abc import Iterator
from contextlib import contextmanager


@contextmanager
def needs_extra(extra: str, *packages: str) -> Iterator[None]:
    """Imports made inside say what to install when one of the ``packages`` is
    missing. Another missing module is not our matter: its error stays."""
    try:
        yield
    except ModuleNotFoundError as error:
        if error.name not in packages:
            raise
        raise ModuleNotFoundError(
            f"No module named {error.name!r}: uv add 'templum[{extra}]'",
            name=error.name,
        ) from error
