from pydantic import BaseModel, Field


class JwtConfig(BaseModel):
    """Which tokens the api trusts: issued by ``ISSUER`` for ``AUDIENCE``,
    signed by a key from ``JWKS_URL``. Nested in the product's settings
    (``JWT: JwtConfig``), it is read from its env (``JWT__ISSUER``).

    ``ROLES_CLAIM`` is a dotted path into the claims: ``roles`` for Auth0
    custom claims, ``realm_access.roles`` for Keycloak.
    """

    ISSUER: str
    AUDIENCE: str
    JWKS_URL: str
    ALGORITHMS: list[str] = Field(default_factory=lambda: ["RS256"])
    USER_ID_CLAIM: str = "sub"
    ROLES_CLAIM: str = "roles"
    LEEWAY_SECONDS: int = Field(default=30, ge=0)
    JWKS_TIMEOUT_SECONDS: float = Field(default=5, gt=0)
    JWKS_MIN_REFRESH_SECONDS: int = Field(default=30, ge=0)
