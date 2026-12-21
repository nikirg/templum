import sys
from collections.abc import Iterator
from types import ModuleType
from unittest.mock import patch

import pytest
from fastapi import Request, Response
from fastapi.testclient import TestClient
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.types import ASGIApp
from typer.testing import CliRunner

from templum import MemoryDatabase, MemoryRunOutputStore, Principal, RunService
from templum.runtime.http import (
    BaseAuthenticator,
    DependencySetup,
    RunTracker,
    TemplumAPI,
    UvicornConfig,
    serve_commands,
)


class AnyCaller(BaseAuthenticator):
    async def authenticate(self, request: Request) -> Principal:
        return Principal(user_id="test")


class EmptySetup(DependencySetup):
    def __init__(self) -> None:
        self.run_service = RunService(MemoryDatabase(), MemoryRunOutputStore())
        self.run_tracker = RunTracker(self.run_service)
        self.authenticator = AnyCaller()
        self.lifecycle: list[str] = []

    async def init(self) -> None:
        self.lifecycle.append("init")

    async def dispose(self) -> None:
        self.lifecycle.append("dispose")


class Tag(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, *, name: str) -> None:
        super().__init__(app)
        self.name = name

    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        response = await call_next(request)
        response.headers["x-tags"] = f"{self.name},{response.headers.get('x-tags', '')}"
        return response


def test_api_initializes_and_disposes_its_setup_around_serving() -> None:
    setups: list[EmptySetup] = []

    def build_setup() -> EmptySetup:
        setups.append(EmptySetup())
        return setups[-1]

    with TestClient(TemplumAPI(build_setup, [])) as client:
        assert client.get("/openapi.json").status_code == 200
        assert setups[0].lifecycle == ["init"]

    assert [setup.lifecycle for setup in setups] == [["init", "dispose"]]


def test_api_takes_fastapi_options_and_middleware_of_the_product() -> None:
    api = TemplumAPI(
        EmptySetup,
        [],
        fastapi_options={"title": "billing", "version": "2.0.0", "docs_url": None},
    )
    api.fastapi.add_middleware(Tag, name="inner")  # ty: ignore[invalid-argument-type]
    api.fastapi.add_middleware(Tag, name="outer")  # ty: ignore[invalid-argument-type]

    with TestClient(api) as client:
        schema = client.get("/openapi.json").json()
        assert schema["info"] == {"title": "billing", "version": "2.0.0"}
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").headers["x-tags"] == "outer,inner,"


def test_api_refuses_fastapi_options_it_owns() -> None:
    with pytest.raises(ValueError, match="cannot set lifespan, on_startup"):
        TemplumAPI(EmptySetup, [], fastapi_options={"on_startup": [], "lifespan": None})


def test_api_fails_its_startup_when_the_setup_cannot_be_built() -> None:
    def build_setup() -> EmptySetup:
        raise OSError("no disk")

    with (
        pytest.raises(OSError, match="no disk"),
        TestClient(TemplumAPI(build_setup, [])),
    ):
        pass


runner = CliRunner()


@pytest.fixture
def api_module() -> Iterator[ModuleType]:
    module = ModuleType("api_for_tests")
    module.api = TemplumAPI(EmptySetup, [])  # ty: ignore[unresolved-attribute]
    module.not_api = object()  # ty: ignore[unresolved-attribute]
    with patch.dict(sys.modules, {"api_for_tests": module}):
        yield module


@pytest.mark.parametrize("server", ["uvicorn", "gunicorn", "hypercorn"])
def test_serve_reports_a_path_that_is_not_an_api(
    api_module: ModuleType, server: str
) -> None:
    result = runner.invoke(serve_commands("api_for_tests:not_api"), [server])

    assert result.exit_code == 1
    assert "api_for_tests:not_api is not a TemplumAPI" in result.output


def test_serve_passes_the_api_path_and_options_to_uvicorn(
    api_module: ModuleType,
) -> None:
    with patch("uvicorn.run") as run:
        result = runner.invoke(
            serve_commands("api_for_tests:api"),
            ["uvicorn", "--port", "9000", "--workers", "2"],
        )

    assert result.exit_code == 0, result.output
    [path], options = run.call_args
    assert path == "api_for_tests:api"
    assert options["port"] == 9000 and options["workers"] == 2


def test_serve_takes_options_from_the_config_and_flags_win(
    api_module: ModuleType,
) -> None:
    commands = serve_commands(
        "api_for_tests:api",
        uvicorn=lambda: UvicornConfig(HOST="0.0.0.0", PORT=9000, WORKERS=3),
    )

    with patch("uvicorn.run") as run:
        result = runner.invoke(commands, ["uvicorn", "--port", "9100"])

    assert result.exit_code == 0, result.output
    _, options = run.call_args
    assert (options["host"], options["port"], options["workers"]) == (
        "0.0.0.0",
        9100,
        3,
    )


def test_serve_reports_invalid_settings_of_a_server(api_module: ModuleType) -> None:
    def invalid() -> UvicornConfig:
        return UvicornConfig.model_validate({"PORT": 0})

    result = runner.invoke(
        serve_commands("api_for_tests:api", uvicorn=invalid), ["uvicorn"]
    )

    assert result.exit_code == 2
    assert "Invalid settings" in result.output


def test_serve_refuses_options_out_of_limits(api_module: ModuleType) -> None:
    result = runner.invoke(
        serve_commands("api_for_tests:api"), ["uvicorn", "--port", "70000"]
    )

    assert result.exit_code == 2
