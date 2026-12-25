from abc import ABC, abstractmethod


class BaseHealthCheck(ABC):
    """One thing the api needs to serve requests, such as its database."""

    name: str

    @abstractmethod
    async def check(self) -> None:
        """Return when the thing works; raise when it does not."""
