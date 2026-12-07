import asyncio
from typing import Annotated, Any

import typer
from pydantic import ValidationError
from templum import configure_run_logging
from templum.runtime.http import SetupFailed, run_api

from app.config import Config, Setup
from app.routers import ROUTERS


def serve(
    host: Annotated[
        str | None, typer.Option(help="Interface to listen on [default: APP_HOST].")
    ] = None,
    port: Annotated[
        int | None,
        typer.Option(min=1, max=65535, help="Port to listen on [default: APP_PORT]."),
    ] = None,
    setup: Annotated[
        Setup | None, typer.Option(help="Setup to run [default: APP_SETUP].")
    ] = None,
) -> None:
    """Serve the api and execute runs."""
    options: dict[str, Any] = {"APP_HOST": host, "APP_PORT": port, "APP_SETUP": setup}
    try:
        config = Config(**{name: value for name, value in options.items() if value})
    except ValidationError as error:
        typer.echo(f"Invalid settings:\n{error}", err=True)
        raise typer.Exit(2) from None

    configure_run_logging()
    try:
        asyncio.run(
            run_api(
                config.build_setup,
                ROUTERS,
                title=config.APP_NAME,
                host=config.APP_HOST,
                port=config.APP_PORT,
                replica_concurrency=config.APP_REPLICA_CONCURRENCY,
            )
        )
    except SetupFailed as error:
        typer.echo(f"Cannot start the {config.APP_SETUP} setup: {error}", err=True)
        raise typer.Exit(1) from None
