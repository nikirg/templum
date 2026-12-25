from templum.batteries.services.users.schemas import IssuedToken
from templum.runtime.clock import utc_now
from templum.runtime.extras import needs_extra
from templum.runtime.service import BaseService

with needs_extra("web", "fastapi"):
    from fastapi import Request, Response


class SessionCookie(BaseService):
    """The token of a browser, in a cookie the scripts of the page cannot read.
    A route signs a browser in with it::

        session_cookie.set(response, await users.issue_token(user.id))
    """

    def __init__(self, name: str = "session", is_secure: bool = True) -> None:
        """``is_secure``: sent only over https; false for local runs."""
        self._name = name
        self._is_secure = is_secure

    @property
    def is_secure(self) -> bool:
        """For other cookies of the product, to be set in the same way."""
        return self._is_secure

    def set(
        self, response: Response, token: IssuedToken, is_remembered: bool = True
    ) -> None:
        """Remembered, it lives as long as the token, otherwise until the
        browser is closed."""
        lifetime = token.stored.expires_at - utc_now()
        response.set_cookie(
            self._name,
            token.token,
            max_age=round(lifetime.total_seconds()) if is_remembered else None,
            httponly=True,
            secure=self._is_secure,
            samesite="lax",
        )

    def clear(self, response: Response) -> None:
        response.delete_cookie(
            self._name, httponly=True, secure=self._is_secure, samesite="lax"
        )

    def read(self, request: Request) -> str | None:
        return request.cookies.get(self._name) or None
