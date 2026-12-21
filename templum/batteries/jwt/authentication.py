import logging
from typing import Any

import jwt
from fastapi import HTTPException, Request, status

from templum.batteries.jwt.config import JwtConfig
from templum.batteries.jwt.keys import JwksKeys
from templum.batteries.users.principal import UserPrincipal
from templum.runtime.http.authentication.base import BaseAuthenticator

logger = logging.getLogger("templum.jwt")


class JwtAuthenticator(BaseAuthenticator):
    """The caller of the bearer JWT in the ``Authorization`` header, issued by
    an identity provider (Keycloak, Auth0, Google, ...): a ``UserPrincipal``
    with the user id and roles taken from the claims, so ``RoleAccessPolicy``
    works with it. Closed in the setup's ``dispose``."""

    def __init__(self, config: JwtConfig) -> None:
        self._config = config
        self._keys = JwksKeys(config)

    async def authenticate(self, request: Request) -> UserPrincipal:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise _unauthorized("a bearer token is required")
        try:
            claims = await self._verified_claims(token)
        except jwt.InvalidTokenError as error:
            raise _unauthorized(str(error)) from error
        user_id = _claim_at(claims, self._config.USER_ID_CLAIM)
        if not isinstance(user_id, str) or not user_id:
            raise _unauthorized(f"the token has no {self._config.USER_ID_CLAIM}")
        roles = _claim_at(claims, self._config.ROLES_CLAIM)
        return UserPrincipal(
            user_id=user_id,
            roles=frozenset(roles if isinstance(roles, list) else []),
        )

    async def close(self) -> None:
        await self._keys.close()

    async def _verified_claims(self, token: str) -> dict[str, Any]:
        key_id = jwt.get_unverified_header(token).get("kid")
        if not isinstance(key_id, str):
            raise jwt.InvalidTokenError("the token names no signing key")
        try:
            key = await self._keys.key_for(key_id)
        except Exception as error:
            logger.exception("fetching the signing keys failed")
            raise jwt.InvalidTokenError("the signing keys are unavailable") from error
        if key is None:
            raise jwt.InvalidTokenError("the token is signed by an unknown key")
        return jwt.decode(
            token,
            key,
            algorithms=self._config.ALGORITHMS,
            audience=self._config.AUDIENCE,
            issuer=self._config.ISSUER,
            leeway=self._config.LEEWAY_SECONDS,
            options={"require": ["exp", "iss", "aud"]},
        )


def _claim_at(claims: dict[str, Any], path: str) -> Any:
    value: Any = claims
    for part in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _unauthorized(reason: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=reason,
        headers={"WWW-Authenticate": "Bearer"},
    )
