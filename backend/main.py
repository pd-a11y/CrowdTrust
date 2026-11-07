"""CrowdTrust API v1 (docs/api/openapi.yaml). Run: uvicorn backend.main:app --reload"""

import json
import logging
import time
import uuid
from typing import Annotated

from fastapi import Depends, FastAPI, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException

from . import logs, models
from .auth import FirebaseVerifier, Identity, InvalidToken, Verifier
from .chain import Chain, NoChain
from .errors import ApiError
from .pipeline import Pipeline
from .scheduler import GoogleOidcVerifier, SchedulerVerifier
from .service import Service
from .settings import Settings
from .store import MemoryStore, Store, StoreUnavailable

log = logging.getLogger(logs.LOGGER)


def default_store(settings: Settings) -> Store:
    if settings.store == "firestore":
        from .firestore_store import FirestoreStore

        return FirestoreStore(project=settings.google_cloud_project or None)
    return MemoryStore()


def default_chain(settings: Settings) -> Chain:
    if settings.chain_rpc_url:
        from .ethereum import EthereumChain

        return EthereumChain(
            settings.chain_rpc_url,
            settings.chain_id,
            settings.chain_contract_address,
            settings.chain_private_key,
            settings.chain_timeout_s,
        )
    return NoChain()


def client_ip(request: Request) -> str:
    """The address the rate limits count (FR-VT-4): the last entry of X-Forwarded-For, which
    Cloud Run appends after whatever the caller sent, so a forged header changes nothing (4.3.3);
    without the header, the peer."""
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.rsplit(",", 1)[-1].strip()
    return request.client.host if request.client else ""


def create_app(
    settings: Settings | None = None,
    verifier: Verifier | None = None,
    store: Store | None = None,
    pipeline: Pipeline | None = None,
    scheduler: SchedulerVerifier | None = None,
    clock=None,
    chain: Chain | None = None,
) -> FastAPI:
    settings = settings or Settings()
    logs.configure(settings.log_level)
    verifier = verifier or FirebaseVerifier(settings.firebase_project_id)
    scheduler = scheduler or GoogleOidcVerifier(
        settings.scheduler_audience, settings.scheduler_service_account
    )
    service = Service(
        settings,
        store or default_store(settings),
        pipeline or Pipeline(),
        clock,
        chain or default_chain(settings),
    )

    app = FastAPI(title="CrowdTrust API", version="1.4.0")
    app.state.service = service
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Location", "Retry-After"],
    )

    def error_response(error: ApiError) -> JSONResponse:
        headers = {"Retry-After": str(error.retry_after)} if error.retry_after else None
        return JSONResponse(error.body(), status_code=error.status, headers=headers)

    @app.exception_handler(ApiError)
    async def api_error(_: Request, error: ApiError):
        return error_response(error)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, error: RequestValidationError):
        return error_response(ApiError(400, "invalid_request", "The request is malformed."))

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, error: HTTPException):
        if error.status_code == 404:
            return error_response(ApiError(404, "not_found", "No such path."))
        return JSONResponse({"detail": error.detail}, status_code=error.status_code)

    # Table 4.9: the store is the one dependency that never degrades; it answers 503 and the client
    # retries.
    @app.exception_handler(StoreUnavailable)
    async def store_unavailable(_: Request, error: StoreUnavailable):
        service.metrics.event("store_unavailable")
        return error_response(
            ApiError(
                503,
                "service_unavailable",
                "The store did not answer.",
                retry_after=settings.store_retry_after_s,
            )
        )

    # FR-HS-9: anything a module throws becomes 503, never 500, and the process goes on.
    @app.exception_handler(Exception)
    async def anything_else(_: Request, error: Exception):
        log.exception("unhandled error")
        service.metrics.event("unhandled_error", kind=type(error).__name__)
        return error_response(
            ApiError(
                503,
                "service_unavailable",
                "Something went wrong.",
                retry_after=settings.service_retry_after_s,
            )
        )

    @app.middleware("http")
    async def guard_and_log(request: Request, call_next):
        """Maintenance mode (4.2.5) in front of the public routes, and one JSON log line per request
        (4.1.7).
        """
        started = time.monotonic()
        path = request.url.path
        public = not path.startswith("/internal") and path != "/healthz"
        if settings.maintenance_mode and public and request.method != "OPTIONS":
            service.metrics.event("maintenance_503")
            response = error_response(
                ApiError(
                    503,
                    "service_unavailable",
                    "CrowdTrust is in maintenance.",
                    retry_after=settings.maintenance_retry_after_s,
                )
            )
        else:
            response = await call_next(request)
        trace = request.headers.get("X-Cloud-Trace-Context", "").split("/")[0]
        log.info(
            json.dumps(
                {
                    "request_id": trace or uuid.uuid4().hex[:16],
                    "method": request.method,
                    "path": path,
                    "status": response.status_code,
                    "ms": round((time.monotonic() - started) * 1000),
                }
            )
        )
        return response

    def identity(request: Request) -> Identity | None:
        header = request.headers.get("Authorization", "")
        if not header:
            return None
        if not header.startswith("Bearer "):
            raise ApiError(401, "unauthorized", "Use a Bearer token.")
        try:
            return verifier.verify(header.removeprefix("Bearer ").strip())
        except InvalidToken as error:
            raise ApiError(401, "unauthorized", "The ID token is not valid.") from error

    def signed_in(who: Annotated[Identity | None, Depends(identity)]) -> Identity:
        if who is None:
            raise ApiError(401, "unauthorized", "Sign in first.")
        return who

    def scheduled(request: Request) -> None:
        """NFR-SC-5: only Cloud Scheduler's OIDC token opens an internal route."""
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            raise ApiError(401, "unauthorized", "Cloud Scheduler's OIDC token is required.")
        try:
            scheduler.verify(header.removeprefix("Bearer ").strip())
        except InvalidToken as error:
            raise ApiError(401, "unauthorized", "The OIDC token is not valid.") from error

    Optional = Annotated[Identity | None, Depends(identity)]
    Required = Annotated[Identity, Depends(signed_in)]
    Scheduled = Annotated[None, Depends(scheduled)]

    @app.get("/healthz", response_model=models.Health)
    def healthz():
        return service.health()

    @app.post("/checks", response_model=models.Check, response_model_exclude_unset=True)
    def create_check(
        body: models.CheckRequest, who: Optional, request: Request, response: Response
    ):
        status, check = service.check(body, who, client_ip(request))
        response.status_code = status
        if status == 202:
            response.headers["Location"] = f"/checks/{check['check_id']}"
            response.headers["Retry-After"] = "1"
        return check

    @app.get("/checks/{check_id}", response_model=models.Check, response_model_exclude_unset=True)
    def get_check(check_id: str, who: Optional):
        return service.get_check(check_id)

    @app.get("/posts/{post_id}", response_model=models.Result)
    def get_post(post_id: str, who: Optional):
        return service.get_post(post_id, who)

    @app.get("/posts/{post_id}/history", response_model=models.History)
    def get_history(post_id: str):
        return service.history(post_id)

    @app.get("/audit/{day}", response_model=models.AuditDay)
    def audit_day(day: Annotated[str, Path(pattern=r"^\d{4}-\d{2}-\d{2}$")]):
        return service.audit_day(day)

    @app.post("/posts/{post_id}/vote", response_model=models.VoteResult)
    def vote(post_id: str, body: models.VoteRequest, who: Required):
        return service.vote(post_id, body.vote, who)

    @app.post("/posts/{post_id}/helpful", status_code=204)
    def rate_explanation(
        post_id: str, body: models.HelpfulRequest, who: Optional, request: Request
    ):
        service.rate_explanation(post_id, body.helpful, client_ip(request))
        return Response(status_code=204)

    @app.post("/posts/{post_id}/report", status_code=204)
    def report_problem(post_id: str, body: models.ReportRequest, who: Optional, request: Request):
        service.report_problem(post_id, body.problem, body.details, client_ip(request))
        return Response(status_code=204)

    @app.get("/me", response_model=models.User)
    def get_me(who: Required):
        return service.me(who)

    @app.delete("/me", status_code=204)
    def delete_me(who: Required):
        service.delete_me(who, verifier.delete_user)
        return Response(status_code=204)

    @app.get("/me/votes", response_model=models.VoteList)
    def my_votes(who: Required):
        return service.my_votes(who)

    @app.get("/needs-votes", response_model=models.NeedsVotesList)
    def needs_votes(who: Required, limit: Annotated[int, Query(ge=1, le=50)] = 20):
        return service.needs_votes(limit)

    @app.post(
        "/internal/recheck", response_model=models.RunSummary, response_model_exclude_unset=True
    )
    def run_recheck(_: Scheduled):
        return service.run_job("recheck")

    @app.post(
        "/internal/chain/batch",
        response_model=models.RunSummary,
        response_model_exclude_unset=True,
    )
    def run_chain_batch(_: Scheduled):
        return service.run_job("chain_batch")

    @app.post(
        "/internal/chain/daily",
        response_model=models.RunSummary,
        response_model_exclude_unset=True,
    )
    def run_chain_daily(
        _: Scheduled, day: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}-\d{2}$")] = None
    ):
        return service.run_job("chain_daily", day=day)

    return app


app = create_app()
