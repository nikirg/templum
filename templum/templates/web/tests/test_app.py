from pydantic import SecretStr
from starlette.testclient import TestClient
from templum.runtime.http import TemplumAPI

from app.config import Config
from app.routers import ROUTERS


def test_api_requires_the_token() -> None:
    config = Config(APP_AUTH_TOKEN=SecretStr("secret"))

    with TestClient(TemplumAPI(config.build_setup, ROUTERS)) as client:
        assert client.get("/runs").status_code == 401
        authorized = client.get("/runs", headers={"authorization": "Bearer secret"})
        assert authorized.status_code == 200
