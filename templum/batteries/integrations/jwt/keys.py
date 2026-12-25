import asyncio
from datetime import datetime, timedelta

import niquests
from jwt import PyJWK, PyJWKSet

from templum.batteries.integrations.jwt.config import JwtConfig
from templum.runtime.clock import utc_now


class SigningKeysUnavailable(Exception):
    """The issuer did not give its keys, so no token can be checked now."""


class JwksKeys:
    """The signing keys of the issuer, fetched from its JWKS url and kept.

    A token signed by a key not seen yet fetches the set again (the issuer
    rotated its keys), at most once per ``JWKS_MIN_REFRESH_SECONDS``, so
    tokens with made-up key ids cannot flood the issuer.
    """

    def __init__(self, config: JwtConfig) -> None:
        self._config = config
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at: datetime | None = None
        self._last_fetch_failed = False
        self._session: niquests.AsyncSession | None = None
        self._fetching = asyncio.Lock()

    async def key_for(self, key_id: str) -> PyJWK | None:
        if key_id not in self._keys and self._may_fetch():
            async with self._fetching:
                if key_id not in self._keys and self._may_fetch():
                    await self._fetch()
        key = self._keys.get(key_id)
        if key is None and self._last_fetch_failed:
            raise SigningKeysUnavailable(self._config.JWKS_URL)
        return key

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    def _may_fetch(self) -> bool:
        min_refresh = timedelta(seconds=self._config.JWKS_MIN_REFRESH_SECONDS)
        return self._fetched_at is None or utc_now() - self._fetched_at >= min_refresh

    async def _fetch(self) -> None:
        if self._session is None:
            self._session = niquests.AsyncSession()
        self._fetched_at = utc_now()
        self._last_fetch_failed = True
        response = await self._session.get(
            self._config.JWKS_URL, timeout=self._config.JWKS_TIMEOUT_SECONDS
        )
        response.raise_for_status()
        key_set = PyJWKSet.from_dict(response.json())
        self._keys = {key.key_id: key for key in key_set.keys if key.key_id}
        self._last_fetch_failed = False
