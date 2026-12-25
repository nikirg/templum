import typer


def hello(
    name: str = typer.Option("World", "--name", "-n", help="Who to greet."),
) -> None:
    """Say hello."""
    typer.echo(f"Hello, {name}!")
