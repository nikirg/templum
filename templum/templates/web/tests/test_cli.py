from unittest.mock import patch

from typer.testing import CliRunner

from app.cli.main import app

runner = CliRunner()


def test_serve_refuses_an_invalid_port() -> None:
    result = runner.invoke(app, ["serve", "--port", "70000"])

    assert result.exit_code == 2


def test_serve_reports_a_setup_that_cannot_be_built() -> None:
    with patch("app.cli.serve.Config.build_setup", side_effect=OSError("no disk")):
        result = runner.invoke(app, ["serve"])

    assert result.exit_code == 1
    assert "Cannot start the local setup: the setup cannot be built: no disk" in (
        result.output
    )
