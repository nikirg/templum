import secrets

from pydantic import BaseModel, SecretStr

from templum.runtime.http.authentication.base import BaseTokenVerifier
from templum.runtime.http.authentication.errors import InvalidToken


class StaticTokenVerifier[T: BaseModel](BaseTokenVerifier[T]):
    """One token for the whole api, always of the same owner: for local runs,
    tests and internal services."""

    def __init__(self, token: SecretStr, claims: T) -> None:
        self._token = token
        self._claims = claims

    async def verify(self, token: str) -> T:
        expected = self._token.get_secret_value()
        if not secrets.compare_digest(token.encode(), expected.encode()):
            raise InvalidToken("wrong token")
        return self._claims
