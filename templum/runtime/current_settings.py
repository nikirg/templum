from collections.abc import Awaitable, Callable

type CurrentSettings[T] = Callable[[], Awaitable[T]]
"""Settings that may change while the app runs, such as those an admin edits:
whoever needs them takes this function and calls it at each use."""


def fixed_settings[T](value: T) -> CurrentSettings[T]:
    """Settings that never change: of a test, a script or a default."""

    async def get() -> T:
        return value

    return get
