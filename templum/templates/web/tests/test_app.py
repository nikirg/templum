from starlette.testclient import TestClient

from app.api import api


def test_api_starts_and_is_ready() -> None:
    with TestClient(api) as client:
        assert client.get("/health/ready").status_code == 200
