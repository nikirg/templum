from typing import Annotated

import typer


def hello(
    name: Annotated[str, typer.Option("--name", "-n", help="Who to greet.")] = "World",
) -> None:
    """Say hello."""
    typer.echo(f"Hello, {name}!")
