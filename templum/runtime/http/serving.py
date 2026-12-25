import importlib
from collections.abc import Callable
from typing import Any

import typer
from fastapi import FastAPI
from pydantic import BaseModel, ValidationError

from templum.runtime.http.servers import GunicornConfig, HypercornConfig, UvicornConfig


def serve_commands(
    api_path: str,
    *,
    uvicorn: Callable[[], UvicornConfig] = UvicornConfig,
    gunicorn: Callable[[], GunicornConfig] = GunicornConfig,
    hypercorn: Callable[[], HypercornConfig] = HypercornConfig,
) -> typer.Typer:
    """The ``serve`` commands of a product's CLI: one per ASGI server, each
    with the options of that server, all serving the ``FastAPI`` app found at
    ``api_path`` (``"module:attribute"``). Every worker of a server imports
    it on its own, so the path is passed instead of the object.

    ``uvicorn``, ``gunicorn`` and ``hypercorn`` give the options of each
    server, usually from the product's settings
    (``uvicorn=lambda: Config().UVICORN``); they are called only when the
    command runs. A flag of the command wins over them.

    A server is installed with its extra: ``templum[uvicorn]``,
    ``templum[gunicorn]``, ``templum[hypercorn]``.
    """
    commands = typer.Typer(help="Serve the api.", no_args_is_help=True)

    @commands.command(name="uvicorn")
    def serve_with_uvicorn(
        host: str | None = typer.Option(None, help="Interface to listen on."),
        port: int | None = typer.Option(
            None, min=1, max=65535, help="Port to listen on."
        ),
        workers: int | None = typer.Option(
            None, min=1, help="Processes serving the api."
        ),
        reload: bool | None = typer.Option(
            None, help="Restart on code changes (development)."
        ),
        proxy_headers: bool | None = typer.Option(
            None, help="Trust X-Forwarded-* headers of proxies."
        ),
        forwarded_allow_ips: str | None = typer.Option(
            None, help="Proxies trusted with X-Forwarded-*, comma separated."
        ),
        timeout_keep_alive: int | None = typer.Option(
            None, min=1, help="Seconds to keep an idle connection."
        ),
    ) -> None:
        """Serve with uvicorn."""
        config = _with_flags(
            _read_config(uvicorn),
            HOST=host,
            PORT=port,
            WORKERS=workers,
            RELOAD=reload,
            PROXY_HEADERS=proxy_headers,
            FORWARDED_ALLOW_IPS=forwarded_allow_ips,
            TIMEOUT_KEEP_ALIVE=timeout_keep_alive,
        )
        _load_api(api_path)
        server = _import_server("uvicorn", "uvicorn")
        server.run(
            api_path,
            host=config.HOST,
            port=config.PORT,
            workers=config.WORKERS,
            reload=config.RELOAD,
            proxy_headers=config.PROXY_HEADERS,
            forwarded_allow_ips=config.FORWARDED_ALLOW_IPS,
            timeout_keep_alive=config.TIMEOUT_KEEP_ALIVE,
        )

    @commands.command(name="gunicorn")
    def serve_with_gunicorn(
        bind: list[str] | None = typer.Option(
            None, "--bind", help="Address to listen on, HOST:PORT; repeat for several."
        ),
        workers: int | None = typer.Option(
            None, min=1, help="Processes serving the api."
        ),
        timeout: int | None = typer.Option(
            None, min=0, help="Seconds before a silent worker is restarted."
        ),
        graceful_timeout: int | None = typer.Option(
            None, min=0, help="Seconds a worker gets to finish on stop."
        ),
        keep_alive: int | None = typer.Option(
            None, min=1, help="Seconds to keep an idle connection."
        ),
    ) -> None:
        """Serve with gunicorn and uvicorn workers."""
        config = _with_flags(
            _read_config(gunicorn),
            BIND=bind,
            WORKERS=workers,
            TIMEOUT=timeout,
            GRACEFUL_TIMEOUT=graceful_timeout,
            KEEP_ALIVE=keep_alive,
        )
        _load_api(api_path)
        base = _import_server("gunicorn.app.base", "gunicorn")
        _import_server("uvicorn_worker", "gunicorn")

        class Application(base.BaseApplication):
            def load_config(self) -> None:
                self.cfg.set("bind", config.BIND)
                self.cfg.set("workers", config.WORKERS)
                self.cfg.set("worker_class", "uvicorn_worker.UvicornWorker")
                self.cfg.set("timeout", config.TIMEOUT)
                self.cfg.set("graceful_timeout", config.GRACEFUL_TIMEOUT)
                self.cfg.set("keepalive", config.KEEP_ALIVE)

            def load(self) -> FastAPI:
                return _load_api(api_path)

        Application().run()

    @commands.command(name="hypercorn")
    def serve_with_hypercorn(
        bind: list[str] | None = typer.Option(
            None, "--bind", help="Address to listen on, HOST:PORT; repeat for several."
        ),
        workers: int | None = typer.Option(
            None, min=1, help="Processes serving the api."
        ),
        keep_alive: int | None = typer.Option(
            None, min=1, help="Seconds to keep an idle connection."
        ),
        graceful_timeout: int | None = typer.Option(
            None, min=0, help="Seconds requests get to finish on stop."
        ),
    ) -> None:
        """Serve with hypercorn."""
        config = _with_flags(
            _read_config(hypercorn),
            BIND=bind,
            WORKERS=workers,
            KEEP_ALIVE=keep_alive,
            GRACEFUL_TIMEOUT=graceful_timeout,
        )
        _load_api(api_path)
        config_module = _import_server("hypercorn.config", "hypercorn")
        run_module = _import_server("hypercorn.run", "hypercorn")
        server_config = config_module.Config()
        server_config.application_path = f"asgi:{api_path}"
        server_config.bind = config.BIND
        server_config.workers = config.WORKERS
        server_config.keep_alive_timeout = config.KEEP_ALIVE
        server_config.graceful_timeout = config.GRACEFUL_TIMEOUT
        raise typer.Exit(run_module.run(server_config))

    return commands


def _read_config[TConfig: BaseModel](read: Callable[[], TConfig]) -> TConfig:
    try:
        return read()
    except ValidationError as error:
        typer.echo(f"Invalid settings:\n{error}", err=True)
        raise typer.Exit(2) from None


def _with_flags[TConfig: BaseModel](config: TConfig, **flags: object) -> TConfig:
    """The config with the flags given on the command line put over it."""
    given = {name: value for name, value in flags.items() if value is not None}
    return config.model_copy(update=given)


def _load_api(api_path: str) -> FastAPI:
    """Import the api, turning every reason it cannot be imported into a
    message and an exit code (``2`` for invalid settings)."""
    module_name, _, attribute = api_path.partition(":")
    try:
        api = getattr(importlib.import_module(module_name), attribute)
    except ValidationError as error:
        typer.echo(f"Invalid settings:\n{error}", err=True)
        raise typer.Exit(2) from None
    except Exception as error:  # noqa: BLE001 - any failure to import is reported the same way
        typer.echo(f"Cannot load the api {api_path}: {error!r}", err=True)
        raise typer.Exit(1) from None
    if not isinstance(api, FastAPI):
        typer.echo(f"{api_path} is not a FastAPI app", err=True)
        raise typer.Exit(1)
    return api


def _import_server(module_name: str, extra: str) -> Any:
    try:
        return importlib.import_module(module_name)
    except ImportError:
        typer.echo(f"The server is not installed: add templum[{extra}]", err=True)
        raise typer.Exit(1) from None
