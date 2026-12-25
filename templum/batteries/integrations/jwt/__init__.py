"""JWTs of an identity provider (Keycloak, Auth0, Google, ...). Needs the
``jwt`` and ``web`` extras (``templum[jwt,web]``).

The setup registers ``JwtVerifier(config.JWT, TokenClaims)`` as
``BaseTokenVerifier``.
"""

from templum.runtime.extras import needs_extra

with needs_extra("jwt", "jwt", "niquests"):
    from templum.batteries.integrations.jwt.config import JwtConfig
    from templum.batteries.integrations.jwt.verifier import JwtVerifier

__all__ = ["JwtConfig", "JwtVerifier"]
