from typer.testing import CliRunner

from app.cli.main import app

runner = CliRunner()


def test_hello_greets_by_name() -> None:
    result = runner.invoke(app, ["hello", "--name", "Ada"])

    assert result.exit_code == 0
    assert "Hello, Ada!" in result.output
