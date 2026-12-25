from typing import Any

import jwt
from pydantic import BaseModel, ValidationError

from templum.batteries.integrations.jwt.config import JwtConfig
from templum.batteries.integrations.jwt.keys import JwksKeys
from templum.runtime.http.authentication.base import BaseTokenVerifier
from templum.runtime.http.authentication.errors import InvalidToken


class JwtVerifier[T: BaseModel](BaseTokenVerifier[T]):
    """Checks the signature, issuer, audience and expiry of a JWT and reads
    its claims into ``claims_model``. A nested claim is reached with an alias::

        class TokenClaims(BaseModel):
            user_id: str = Field(validation_alias="sub")
            roles: list[str] = Field(
                validation_alias=AliasPath("realm_access", "roles")
            )
    """

    def __init__(self, config: JwtConfig, claims_model: type[T]) -> None:
        self._config = config
        self._claims_model = claims_model
        self._keys = JwksKeys(config)

    async def dispose(self) -> None:
        await self._keys.close()

    async def verify(self, token: str) -> T:
        try:
            return self._claims_model.model_validate(await self._decode(token))
        except (jwt.InvalidTokenError, ValidationError) as error:
            raise InvalidToken(str(error)) from error

    async def _decode(self, token: str) -> dict[str, Any]:
        key_id = jwt.get_unverified_header(token).get("kid")
        if not isinstance(key_id, str):
            raise InvalidToken("the token names no signing key")
        key = await self._keys.key_for(key_id)
        if key is None:
            raise InvalidToken("the token is signed by an unknown key")
        return jwt.decode(
            token,
            key,
            algorithms=self._config.ALGORITHMS,
            audience=self._config.AUDIENCE,
            issuer=self._config.ISSUER,
            leeway=self._config.LEEWAY_SECONDS,
            options={"require": ["exp", "iss", "aud"]},
        )
