import importlib
from typing import Annotated, Any

import typer
from pydantic import ValidationError

from templum.runtime.http.api import TemplumAPI

Workers = Annotated[int, typer.Option(min=1, help="Processes serving the api.")]
Binds = Annotated[
    list[str] | None,
    typer.Option("--bind", help="Address to listen on, HOST:PORT; repeat for several."),
]


def serve_commands(api_path: str) -> typer.Typer:
    """The ``serve`` commands of a product's CLI: one per ASGI server, each
    with the options of that server, all serving the ``TemplumAPI`` found at
    ``api_path`` (``"module:attribute"``). Every worker of a server imports
    it on its own, so the path is passed instead of the object.

    A server is installed with its extra: ``templum[uvicorn]``,
    ``templum[gunicorn]``, ``templum[hypercorn]``.
    """
    commands = typer.Typer(help="Serve the api and execute runs.", no_args_is_help=True)

    @commands.command()
    def uvicorn(
        host: Annotated[
            str, typer.Option(help="Interface to listen on.")
        ] = "127.0.0.1",
        port: Annotated[
            int, typer.Option(min=1, max=65535, help="Port to listen on.")
        ] = 8000,
        workers: Workers = 1,
        reload: Annotated[
            bool, typer.Option(help="Restart on code changes (development).")
        ] = False,
        proxy_headers: Annotated[
            bool, typer.Option(help="Trust X-Forwarded-* headers of proxies.")
        ] = True,
        forwarded_allow_ips: Annotated[
            str,
            typer.Option(help="Proxies trusted with X-Forwarded-*, comma separated."),
        ] = "127.0.0.1",
        timeout_keep_alive: Annotated[
            int, typer.Option(min=1, help="Seconds to keep an idle connection.")
        ] = 5,
    ) -> None:
        """Serve with uvicorn."""
        _load_api(api_path)
        server = _import_server("uvicorn", "uvicorn")
        server.run(
            api_path,
            host=host,
            port=port,
            workers=workers,
            reload=reload,
            proxy_headers=proxy_headers,
            forwarded_allow_ips=forwarded_allow_ips,
            timeout_keep_alive=timeout_keep_alive,
            # Leaves logging to the api, which labels lines written in runs.
            log_config=None,
        )

    @commands.command()
    def gunicorn(
        bind: Binds = None,
        workers: Workers = 1,
        timeout: Annotated[
            int,
            typer.Option(min=0, help="Seconds before a silent worker is restarted."),
        ] = 30,
        graceful_timeout: Annotated[
            int, typer.Option(min=0, help="Seconds a worker gets to finish on stop.")
        ] = 30,
        keep_alive: Annotated[
            int, typer.Option(min=1, help="Seconds to keep an idle connection.")
        ] = 5,
    ) -> None:
        """Serve with gunicorn and uvicorn workers."""
        _load_api(api_path)
        base = _import_server("gunicorn.app.base", "gunicorn")
        _import_server("uvicorn_worker", "gunicorn")

        class Application(base.BaseApplication):
            def load_config(self) -> None:
                self.cfg.set("bind", bind or ["127.0.0.1:8000"])
                self.cfg.set("workers", workers)
                self.cfg.set("worker_class", "uvicorn_worker.UvicornWorker")
                self.cfg.set("timeout", timeout)
                self.cfg.set("graceful_timeout", graceful_timeout)
                self.cfg.set("keepalive", keep_alive)

            def load(self) -> TemplumAPI:
                return _load_api(api_path)

        Application().run()

    @commands.command()
    def hypercorn(
        bind: Binds = None,
        workers: Workers = 1,
        keep_alive: Annotated[
            int, typer.Option(min=1, help="Seconds to keep an idle connection.")
        ] = 5,
        graceful_timeout: Annotated[
            int, typer.Option(min=0, help="Seconds requests get to finish on stop.")
        ] = 3,
    ) -> None:
        """Serve with hypercorn."""
        _load_api(api_path)
        config_module = _import_server("hypercorn.config", "hypercorn")
        run_module = _import_server("hypercorn.run", "hypercorn")
        config = config_module.Config()
        config.application_path = f"asgi:{api_path}"
        config.bind = bind or ["127.0.0.1:8000"]
        config.workers = workers
        config.keep_alive_timeout = keep_alive
        config.graceful_timeout = graceful_timeout
        raise typer.Exit(run_module.run(config))

    return commands


def _load_api(api_path: str) -> TemplumAPI:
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
    if not isinstance(api, TemplumAPI):
        typer.echo(f"{api_path} is not a TemplumAPI", err=True)
        raise typer.Exit(1)
    return api


def _import_server(module_name: str, extra: str) -> Any:
    try:
        return importlib.import_module(module_name)
    except ImportError:
        typer.echo(f"The server is not installed: add templum[{extra}]", err=True)
        raise typer.Exit(1) from None
