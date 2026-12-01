"""The Error model (figure 4.1, API layer): every failure is answered with the Error schema and a
status, never 500 (FR-HS-9). The service raises codes; only this module knows their statuses."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from .. import logs
from ..adapters.store import StoreUnavailable
from ..metrics import Metrics
from ..service.errors import ServiceError
from ..settings import Settings

log = logging.getLogger(logs.LOGGER)

STATUS = {
    "invalid_request": 400,
    "unauthorized": 401,
    "email_not_verified": 403,
    "consent_required": 403,
    "not_found": 404,
    "already_voted": 409,
    "voting_closed": 409,
    "already_running": 409,
    "post_unreadable": 422,
    "check_failed": 422,
    "rate_limited": 429,
    "service_unavailable": 503,
}


def error_response(error: ServiceError) -> JSONResponse:
    headers = {"Retry-After": str(error.retry_after)} if error.retry_after else None
    return JSONResponse(error.body(), status_code=STATUS[error.code], headers=headers)


def unhandled_answer(error: Exception, metrics: Metrics, settings: Settings) -> JSONResponse:
    """FR-HS-9: anything a module throws is answered 503, never 500, and the process goes on.
    Called while `error` is being handled: it writes the error's one log record, with the stack,
    and counts the event."""
    log.exception("unhandled error")
    metrics.event("unhandled_error", kind=type(error).__name__)
    return error_response(
        ServiceError(
            "service_unavailable",
            "Something went wrong.",
            retry_after=settings.service_retry_after_s,
        )
    )


def install(app: FastAPI, metrics: Metrics, settings: Settings) -> None:
    """Registers the handlers that turn every exception into the Error schema."""

    @app.exception_handler(ServiceError)
    async def service_error(_: Request, error: ServiceError):
        return error_response(error)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, error: RequestValidationError):
        return error_response(ServiceError("invalid_request", "The request is malformed."))

    # Every non-2xx answer is the Error schema (4.1.3): a path that does not exist is not_found;
    # anything else Starlette refuses, such as a method the path does not have (405), is a request
    # outside the contract, which table B-2 answers 400 invalid_request.
    @app.exception_handler(HTTPException)
    async def http_error(_: Request, error: HTTPException):
        if error.status_code == 404:
            return error_response(ServiceError("not_found", "No such path."))
        return error_response(
            ServiceError("invalid_request", "The request is not part of the API.")
        )

    # Table 4.9: the store is the one dependency that never degrades; it answers 503 and the client
    # retries.
    @app.exception_handler(StoreUnavailable)
    async def store_unavailable(_: Request, error: StoreUnavailable):
        metrics.event("store_unavailable")
        return error_response(
            ServiceError(
                "service_unavailable",
                "The store did not answer.",
                retry_after=settings.store_retry_after_s,
            )
        )

    # What a route throws is answered inside CORS (`unhandled` in routes.py). This handler runs
    # outside every middleware, so it is left with what a middleware itself throws, and its answer
    # carries no CORS header.
    @app.exception_handler(Exception)
    async def anything_else(_: Request, error: Exception):
        return unhandled_answer(error, metrics, settings)
