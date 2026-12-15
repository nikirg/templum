from unittest.mock import patch

from typer.testing import CliRunner

from app.cli.main import app

runner = CliRunner()


def test_serve_refuses_an_invalid_port() -> None:
    result = runner.invoke(app, ["serve", "uvicorn", "--port", "70000"])

    assert result.exit_code == 2


def test_serve_reports_an_api_that_cannot_be_loaded() -> None:
    with patch("importlib.import_module", side_effect=OSError("no disk")):
        result = runner.invoke(app, ["serve", "uvicorn"])

    assert result.exit_code == 1
    assert "Cannot load the api app.api:api: OSError('no disk')" in result.output
