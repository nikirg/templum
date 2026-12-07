import typer

from app.cli.serve import serve

PROJECT_NAME = "{{project_name}}"

app = typer.Typer(name=PROJECT_NAME, help=f"{PROJECT_NAME} CLI.", no_args_is_help=True)
app.command()(serve)


# A callback makes typer dispatch by subcommand name instead of treating a
# lone command as the root.
@app.callback()
def _root() -> None:
    pass


def main() -> None:
    app()
