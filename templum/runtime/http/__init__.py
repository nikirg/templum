"""Tools for the HTTP api of a product.

The runtime does not build entity routes: every router is written in the
product. These are the pieces routers are made of, and the app around them. Needs the
``web`` extra (``templum[web]``). Waiting for runs exists only here: an api
client may wait for the runs its write started, code inside a run cannot.
"""

from templum.runtime.http.app import SetupFailed, create_api, run_api
from templum.runtime.http.authentication import Authenticator, StaticTokenAuthenticator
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

__all__ = [
    "Authenticator",
    "CurrentPrincipal",
    "DeleteRequest",
    "DependencyInjector",
    "DependencySetup",
    "EntityPage",
    "EntityResponse",
    "EntityWriteResponse",
    "RunTracker",
    "SetupFailed",
    "StaticTokenAuthenticator",
    "WriteRequest",
    "create_api",
    "install_error_handlers",
    "run_api",
    "run_router",
]
