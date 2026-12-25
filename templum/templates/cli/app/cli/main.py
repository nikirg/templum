import typer

from app.cli.hello import hello

PROJECT_NAME = "{{project_name}}"

app = typer.Typer(name=PROJECT_NAME, help=f"{PROJECT_NAME} CLI.", no_args_is_help=True)
app.command()(hello)


# A callback makes typer dispatch by subcommand name instead of treating a
# lone command as the root.
@app.callback()
def _root() -> None:
    pass


def main() -> None:
    app()
