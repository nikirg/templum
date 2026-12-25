import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Annotated, Any, ClassVar

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm
from pydantic import AliasPath, BaseModel, Field

from templum import DependencySetup
from templum.batteries.jwt import JwtConfig, JwtVerifier
from templum.batteries.jwt.keys import JwksKeys, SigningKeysUnavailable
from templum.runtime.http import BaseTokenVerifier, TemplumAPI

ISSUER = "https://id.example.com/realms/billing"
AUDIENCE = "billing-api"


class SigningKey:
    def __init__(self, key_id: str) -> None:
        self.key_id = key_id
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    def public_jwk(self) -> dict[str, Any]:
        jwk = RSAAlgorithm.to_jwk(self.private.public_key(), as_dict=True)
        return {**jwk, "kid": self.key_id, "use": "sig", "alg": "RS256"}

    def token(self, **claims: Any) -> str:
        now = datetime.now(UTC)
        payload = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": "user-1",
            "exp": now + timedelta(minutes=5),
            "realm_access": {"roles": ["billing"]},
            **claims,
        }
        return jwt.encode(
            payload, self.private, algorithm="RS256", headers={"kid": self.key_id}
        )


class JwksServer(BaseHTTPRequestHandler):
    keys: ClassVar[list[SigningKey]] = []
    requests: ClassVar[int] = 0

    def do_GET(self) -> None:
        type(self).requests += 1
        body = json.dumps({"keys": [key.public_jwk() for key in self.keys]})
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, format: str, *args: Any) -> None:
        pass


@pytest.fixture
def jwks_url() -> Iterator[str]:
    JwksServer.keys = []
    JwksServer.requests = 0
    server = HTTPServer(("127.0.0.1", 0), JwksServer)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/certs"
    server.shutdown()


class TokenClaims(BaseModel):
    user_id: str = Field(validation_alias="sub")
    roles: list[str] = Field(validation_alias=AliasPath("realm_access", "roles"))


CurrentUser = Annotated[TokenClaims, Depends(BaseTokenVerifier.authenticate)]

me_router = APIRouter()


@me_router.get("/me")
async def me(user: CurrentUser) -> dict[str, Any]:
    return {"user_id": user.user_id, "roles": user.roles}


class JwtSetup(DependencySetup):
    def __init__(self, config: JwtConfig) -> None:
        jwt_verifier = JwtVerifier(config, TokenClaims)
        self.register(jwt_verifier, as_type=BaseTokenVerifier)


@pytest.fixture
def client(jwks_url: str) -> Iterator[TestClient]:
    config = JwtConfig(
        ISSUER=ISSUER,
        AUDIENCE=AUDIENCE,
        JWKS_URL=jwks_url,
        JWKS_MIN_REFRESH_SECONDS=0,
    )
    with TestClient(TemplumAPI(lambda: JwtSetup(config), [me_router])) as client:
        yield client


def bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


def test_a_valid_token_is_the_caller_with_its_roles(client: TestClient) -> None:
    key = SigningKey("k1")
    JwksServer.keys = [key]

    response = client.get("/me", headers=bearer(key.token()))

    assert response.status_code == 200
    assert response.json() == {"user_id": "user-1", "roles": ["billing"]}


@pytest.mark.parametrize(
    "claims",
    [
        {"exp": datetime.now(UTC) - timedelta(hours=1)},
        {"aud": "another-api"},
        {"iss": "https://evil.example.com"},
        {"realm_access": {}},
    ],
)
def test_a_token_not_meant_for_the_api_is_refused(
    client: TestClient, claims: dict[str, Any]
) -> None:
    key = SigningKey("k1")
    JwksServer.keys = [key]

    response = client.get("/me", headers=bearer(key.token(**claims)))

    assert response.status_code == 401


def test_a_token_of_an_unknown_key_or_none_is_refused(client: TestClient) -> None:
    JwksServer.keys = [SigningKey("k1")]
    forged = SigningKey("k1")

    assert client.get("/me").status_code == 401
    assert client.get("/me", headers=bearer(forged.token())).status_code == 401
    assert (
        client.get("/me", headers=bearer(SigningKey("k9").token())).status_code == 401
    )


def test_rotated_keys_are_fetched_again(client: TestClient) -> None:
    old, new = SigningKey("k1"), SigningKey("k2")
    JwksServer.keys = [old]
    assert client.get("/me", headers=bearer(old.token())).status_code == 200

    JwksServer.keys = [old, new]
    assert client.get("/me", headers=bearer(new.token())).status_code == 200
    assert client.get("/me", headers=bearer(old.token())).status_code == 200
    assert JwksServer.requests == 2


@pytest.mark.asyncio
async def test_unknown_key_ids_do_not_flood_the_issuer(jwks_url: str) -> None:
    JwksServer.keys = [SigningKey("k1")]
    keys = JwksKeys(JwtConfig(ISSUER=ISSUER, AUDIENCE=AUDIENCE, JWKS_URL=jwks_url))

    for key_id in ("k1", "made-up-1", "made-up-2", "made-up-3"):
        await keys.key_for(key_id)
    await keys.close()

    assert JwksServer.requests == 1


@pytest.mark.asyncio
async def test_unavailable_issuer_is_not_taken_for_a_bad_token() -> None:
    config = JwtConfig(ISSUER=ISSUER, AUDIENCE=AUDIENCE, JWKS_URL="http://127.0.0.1:1")
    verifier = JwtVerifier(config, TokenClaims)
    token = SigningKey("k1").token()

    with pytest.raises(Exception, match="127"):
        await verifier.verify(token)
    with pytest.raises(SigningKeysUnavailable):
        await verifier.verify(token)
    await verifier.dispose()
