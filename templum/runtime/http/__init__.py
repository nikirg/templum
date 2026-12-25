"""The HTTP api of a product and the commands that serve it. Needs the ``web``
extra (``templum[web]``) and the extra of a server."""

from templum.runtime.http.api import TemplumAPI
from templum.runtime.http.authentication.base import BaseTokenVerifier
from templum.runtime.http.authentication.errors import InvalidToken
from templum.runtime.http.authentication.static_token import StaticTokenVerifier
from templum.runtime.http.dependencies import DependencyInjector
from templum.runtime.http.servers import GunicornConfig, HypercornConfig, UvicornConfig
from templum.runtime.http.serving import serve_commands

__all__ = [
    "BaseTokenVerifier",
    "DependencyInjector",
    "GunicornConfig",
    "HypercornConfig",
    "InvalidToken",
    "StaticTokenVerifier",
    "TemplumAPI",
    "UvicornConfig",
    "serve_commands",
]
