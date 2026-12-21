"""Tools for the HTTP api of a product.

The runtime does not build entity routes: every router is written in the
product. These are the pieces routers are made of, the api around them and
the commands that serve it. Needs the ``web`` extra (``templum[web]``) and
the extra of a server. Waiting for runs exists only here: an api client may
wait for the runs its write started, code inside a run cannot.
"""

from templum.runtime.http.api import TemplumAPI
from templum.runtime.http.authentication.base import BaseAuthenticator
from templum.runtime.http.authentication.static_token import StaticTokenAuthenticator
from templum.runtime.http.dependencies import (
    CurrentPrincipal,
    DependencyInjector,
    DependencySetup,
)
from templum.runtime.http.errors import install_error_handlers
from templum.runtime.http.messages import (
    DeleteRequest,
    EntityPage,
    EntityResponse,
    EntityWriteResponse,
    WriteRequest,
)
from templum.runtime.http.run_routes import run_router
from templum.runtime.http.run_tracker import RunTracker
from templum.runtime.http.servers import GunicornConfig, HypercornConfig, UvicornConfig
from templum.runtime.http.serving import serve_commands

__all__ = [
    "BaseAuthenticator",
    "CurrentPrincipal",
    "DeleteRequest",
    "DependencyInjector",
    "DependencySetup",
    "EntityPage",
    "EntityResponse",
    "EntityWriteResponse",
    "GunicornConfig",
    "HypercornConfig",
    "RunTracker",
    "StaticTokenAuthenticator",
    "TemplumAPI",
    "UvicornConfig",
    "WriteRequest",
    "install_error_handlers",
    "run_router",
    "serve_commands",
]
