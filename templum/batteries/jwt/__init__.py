"""Signing in with JWTs of an identity provider (Keycloak, Auth0, Google,
...). Needs the ``jwt`` and ``web`` extras (``templum[jwt,web]``).

Nest ``JwtConfig`` in the product's settings (``JWT__ISSUER``,
``JWT__AUDIENCE``, ``JWT__JWKS_URL``), use ``JwtAuthenticator(config.JWT)`` as
the setup's authenticator and close it in the setup's ``dispose``.
"""

from templum.batteries.jwt.authentication import JwtAuthenticator
from templum.batteries.jwt.config import JwtConfig

__all__ = ["JwtAuthenticator", "JwtConfig"]
