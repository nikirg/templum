from pydantic import SecretStr
from starlette.testclient import TestClient
from templum.runtime.http import create_api

from app.config import Config
from app.routers import ROUTERS


def test_api_requires_the_token() -> None:
    setup = Config(APP_AUTH_TOKEN=SecretStr("secret")).build_setup()

    with TestClient(create_api(setup, ROUTERS)) as client:
        assert client.get("/runs").status_code == 401
        authorized = client.get("/runs", headers={"authorization": "Bearer secret"})
        assert authorized.status_code == 200
