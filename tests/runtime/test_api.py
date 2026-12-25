import sys
from collections.abc import Iterator
from types import ModuleType
from unittest.mock import patch

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from templum import BaseService, DependencySetup
from templum.runtime.http import (
    DependencyInjector,
    UvicornConfig,
    serve_commands,
)


class Lifecycle(BaseService):
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def init(self) -> None:
        self.calls.append("init")

    async def dispose(self) -> None:
        self.calls.append("dispose")


class EmptySetup(DependencySetup):
    pass


def test_api_initializes_and_disposes_its_setup_around_serving() -> None:
    lifecycle = Lifecycle()
    setup = EmptySetup()
    setup.register(lifecycle)
    api = FastAPI(lifespan=setup.lifespan)

    with TestClient(api) as client:
        assert client.get("/openapi.json").status_code == 200
        assert lifecycle.calls == ["init"]
    assert lifecycle.calls == ["init", "dispose"]

    # Tests start one api many times.
    with TestClient(api):
        pass
    assert lifecycle.calls == ["init", "dispose"] * 2


def test_api_without_a_setup_says_what_is_missing() -> None:
    api = FastAPI()

    @api.get("/")
    async def read(
        lifecycle: Lifecycle = Depends(DependencyInjector.provide(Lifecycle)),
    ) -> None: ...

    with (
        TestClient(api) as client,
        pytest.raises(RuntimeError, match=r"FastAPI\(lifespan="),
    ):
        client.get("/")


runner = CliRunner()


@pytest.fixture
def api_module() -> Iterator[ModuleType]:
    module = ModuleType("api_for_tests")
    module.api = FastAPI(lifespan=EmptySetup().lifespan)  # ty: ignore[unresolved-attribute]
    module.not_api = object()  # ty: ignore[unresolved-attribute]
    with patch.dict(sys.modules, {"api_for_tests": module}):
        yield module


@pytest.mark.parametrize("server", ["uvicorn", "gunicorn", "hypercorn"])
def test_serve_reports_a_path_that_is_not_an_api(
    api_module: ModuleType, server: str
) -> None:
    result = runner.invoke(serve_commands("api_for_tests:not_api"), [server])

    assert result.exit_code == 1
    assert "api_for_tests:not_api is not a FastAPI app" in result.output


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
