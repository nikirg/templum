from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from templum.runtime.entities.errors import (
    AccessDenied,
    EntityBusy,
    EntityNotFound,
    WriteRejected,
)
from templum.runtime.runs.errors import RunNotFound, RunNotRetryable
from templum.runtime.storage.errors import ReferenceViolation, TransactionConflict

_ERROR_STATUS_CODES: dict[type[Exception], int] = {
    AccessDenied: status.HTTP_403_FORBIDDEN,
    EntityNotFound: status.HTTP_404_NOT_FOUND,
    RunNotFound: status.HTTP_404_NOT_FOUND,
    EntityBusy: status.HTTP_409_CONFLICT,
    RunNotRetryable: status.HTTP_409_CONFLICT,
    TransactionConflict: status.HTTP_409_CONFLICT,
    WriteRejected: status.HTTP_422_UNPROCESSABLE_CONTENT,
    ReferenceViolation: status.HTTP_422_UNPROCESSABLE_CONTENT,
}


def install_error_handlers(app: FastAPI) -> None:
    """Answer the runtime's errors with their status codes, so routers raise
    them as they are."""
    for error_type, status_code in _ERROR_STATUS_CODES.items():
        app.add_exception_handler(error_type, _error_handler(status_code))
    app.add_exception_handler(ValidationError, _validation_error_handler)


def _error_handler(
    status_code: int,
) -> Callable[[Request, Exception], Awaitable[JSONResponse]]:
    async def handle(request: Request, error: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, status_code=status_code)

    return handle


async def _validation_error_handler(request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, ValidationError)
    return JSONResponse(
        {"detail": error.errors(include_url=False, include_context=False)},
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )
