"""JWTs of an identity provider (Keycloak, Auth0, Google, ...). Needs the
``jwt`` and ``web`` extras (``templum[jwt,web]``).

The setup registers ``JwtVerifier(config.JWT, TokenClaims)`` as
``BaseTokenVerifier``.
"""

from templum.batteries.jwt.config import JwtConfig
from templum.batteries.jwt.verifier import JwtVerifier

__all__ = ["JwtConfig", "JwtVerifier"]
