import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, ClassVar

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import APIRouter
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm

from templum import MemoryDatabase, MemoryRunOutputStore, RunService
from templum.batteries.jwt import JwtAuthenticator, JwtConfig
from templum.batteries.jwt.keys import JwksKeys
from templum.batteries.users import UserPrincipal
from templum.runtime.http import (
    CurrentPrincipal,
    DependencySetup,
    RunTracker,
    TemplumAPI,
)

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


me_router = APIRouter()


@me_router.get("/me")
async def me(caller: CurrentPrincipal) -> dict[str, Any]:
    assert isinstance(caller, UserPrincipal)
    return {"user_id": caller.user_id, "roles": sorted(caller.roles)}


class JwtSetup(DependencySetup):
    def __init__(self, config: JwtConfig) -> None:
        self.run_service = RunService(MemoryDatabase(), MemoryRunOutputStore())
        self.run_tracker = RunTracker(self.run_service)
        self.jwt_authenticator = JwtAuthenticator(config)
        self.authenticator = self.jwt_authenticator

    async def dispose(self) -> None:
        await self.jwt_authenticator.close()


@pytest.fixture
def client(jwks_url: str) -> Iterator[TestClient]:
    config = JwtConfig(
        ISSUER=ISSUER,
        AUDIENCE=AUDIENCE,
        JWKS_URL=jwks_url,
        ROLES_CLAIM="realm_access.roles",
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
