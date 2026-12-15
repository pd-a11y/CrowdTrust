"""«module» Routes (figure 4.4): CrowdTrust API v1 (docs/api/openapi.yaml) over the service, with
CORS, the Error model, the caller's identity and the rate limits (figure 4.1, API layer).

The routes come in two sets, the public ones and the internal ones the scheduler calls (4.1.3).
`Settings.service_role` decides which are mounted (C.2, figure 4.2): the public service has only
the public paths, the internal service only the three internal routes, and a path of the other
side answers 404 not_found like any unknown path. GET /health is on both: it is each service's
startup probe.
"""

import json
import logging
import re
import time
import uuid
from typing import Annotated

from fastapi import Depends, FastAPI, Path, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import Field

from .. import logs, metrics
from ..pipeline.budget import Deadline
from ..pipeline.interfaces import CheckRequest
from ..service.errors import ServiceError
from ..service.identity import Identity
from ..service.service import Service
from ..settings import Settings
from . import document, errors, models
from .errors import error_response
from .rate_limiter import RateLimiter, client_ip
from .verifier import InvalidToken, SchedulerVerifier, Verifier, VerifierUnavailable

log = logging.getLogger(logs.LOGGER)

# 4.1.3: the client's version goes to the log line; a longer header is cut, not refused.
CLIENT_VERSION_LOGGED = 64
# Table 4.10, B.13: the client's count of the posts it failed to recognise, a whole number from 1
# to 99 with no leading zero; any other value is ignored, so one request cannot claim an unbounded
# count and a malformed report never breaks the request.
RECOGNITION_FAILURES = re.compile(r"[1-9][0-9]?")
# FR-HS-9: what the last handler (api/errors.py) answers for an exception a middleware raised.
UNHANDLED_STATUS = 503

# The path parameter post_id has the contract's PostId pattern, so a post ID of another form is a
# request outside the contract, answered 400 invalid_request (4.1.3) like a malformed day; an ID of
# the right form that names no post is 404 not_found.
PostId = Annotated[str, Path(pattern=models.POST_ID_PATTERN)]
# The day of POST /internal/chain/daily, yesterday when it is left out. The pattern sits on the
# string itself, as on the models' fields left out, so the document offers no null.
OptionalDay = Annotated[
    Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")] | models.Absent, Query()
]


def operation(
    operation_id: str, tag: str, security: list[dict], *requirements: str, internal: bool = False
) -> dict:
    """What a route declares of its operation besides its answers, as the contract writes it: its
    name, its tag, who may call it and the requirements it serves. `security` is the kind of token
    the route takes through its dependencies (api/document.py names the four kinds); `internal`
    marks the three routes only Cloud Scheduler calls (`x-internal`)."""
    extra = {"security": security, "x-requirements": list(requirements)}
    if internal:
        extra["x-internal"] = True
    return {"operation_id": operation_id, "tags": [tag], "openapi_extra": extra}


def error_answers(*statuses: int) -> dict[int, dict]:
    """The `responses` a route declares for the error answers the contract gives its operation:
    each is the Error schema (4.1.3), so the generated document lists the operation's statuses as
    the contract does (4.1.1, rule two). A 429 or a 503 asks the client to wait, so it also
    declares the Retry-After header, which api/errors.py sends with an error that gives a wait."""
    answers = {}
    for status in statuses:
        answers[status] = {"model": models.Error}
        if status in (429, 503):
            answers[status]["headers"] = document.RETRY_AFTER
    return answers


# POST /checks: a check still running is answered 202 with the Check (FR-CL-6), the address to
# poll and how long to wait first, as create_check sends them.
STILL_RUNNING = {
    202: {
        "model": models.Check,
        "description": "The check is still running.",
        "headers": {
            "Location": {
                "description": "URL of the running check, `/checks/{check_id}`.",
                "schema": {"type": "string"},
            },
            **document.RETRY_AFTER,
        },
    }
}


def create_api(
    service: Service,
    verifier: Verifier | None,
    scheduler: SchedulerVerifier | None,
    settings: Settings,
    limits: RateLimiter,
) -> FastAPI:
    """The verifier is needed only with the public routes, the scheduler's only with the internal
    ones."""
    # 4.1.3: an answer outside 2xx is the Error object. A served path with a slash added is a path
    # the service does not serve, so it gets the 404 of any other and no redirect.
    app = FastAPI(
        title="CrowdTrust API",
        version="1.14.0",
        openapi_tags=[{"name": tag} for tag in document.TAGS],
        redirect_slashes=False,
    )
    app.state.service = service

    # A middleware added later runs outside the ones added before it: the log line is outermost,
    # then CORS, then maintenance, then `unhandled`, so a maintenance 503 and the 503 of an
    # unhandled exception carry the CORS headers and the browser can read them.
    @app.middleware("http")
    async def unhandled(request: Request, call_next):
        """FR-HS-9: an exception that none of the handlers of api/errors.py for its own type
        answers, further in, is answered 503 here, inside CORS."""
        try:
            return await call_next(request)
        except Exception as error:
            return errors.unhandled_answer(error, service.metrics, settings)

    @app.middleware("http")
    async def maintenance(request: Request, call_next):
        """Maintenance mode (4.2.5): the public and the internal routes alike answer 503, so
        nothing is written (the three jobs are paused with it, infra/maintenance.sh). /health goes
        on answering, since it is the platform's probe, and so does a CORS preflight."""
        held = request.url.path != "/health" and request.method != "OPTIONS"
        if settings.maintenance_mode and held:
            service.metrics.event("maintenance_503")
            return error_response(
                ServiceError(
                    "service_unavailable",
                    "CrowdTrust is in maintenance.",
                    retry_after=settings.maintenance_retry_after_s,
                )
            )
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_methods=["GET", "POST", "DELETE"],
        # 4.1.3: the clients send their version in X-Client-Version; table 4.10: their count of
        # the posts they failed to recognise in X-Client-Recognition-Failures.
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Client-Version",
            "X-Client-Recognition-Failures",
        ],
        expose_headers=["Location", "Retry-After"],
    )

    errors.install(app, service.metrics, settings)

    @app.middleware("http")
    async def log_request(request: Request, call_next):
        """One JSON log line per request (4.1.7, 4.2.5), also for a request a route or a middleware
        raised in. What a route raised was answered 503 further in. The last handler, which
        answers 503 for what a middleware raised, sits outside this one, so the line is written
        here with that status and the exception goes on to it. The client's report of the posts it
        failed to recognise is logged first, whatever the request's answer will be."""
        report_recognition_failures(request, service.metrics)
        started = time.monotonic()
        record, token = metrics.start_request()
        try:
            response = await call_next(request)
        except Exception:
            log.info(json.dumps(request_line(request, UNHANDLED_STATUS, started, record)))
            raise
        finally:
            metrics.end_request(token)
        log.info(json.dumps(request_line(request, response.status_code, started, record)))
        return response

    # Figure 4.1: the API layer limits (FR-VT-4, 4.1.7), before the service is called.
    def rate_limit(
        limit: str,
        key: str,
        per_minute: int,
        per_day: int | None,
        message: str,
        daily_503: bool = False,
    ) -> None:
        """429 rate_limited with retry_after; over the daily limit D of the checks, 503 (C.2).
        Each refusal is an event of table 4.10 named by its `limit` (checks, votes, feedback,
        reports) and window, never by its key, which holds an IP address or an account."""
        refused = limits.hit(key, per_minute, per_day)
        if refused is None:
            return
        if daily_503 and refused.window == "day":
            service.metrics.event("checks_daily_limit")
            raise ServiceError(
                "service_unavailable",
                "The day's checks from this address are used up.",
                retry_after=refused.retry_after,
            )
        service.metrics.event("rate_limited", limit=limit, window=refused.window)
        raise ServiceError("rate_limited", message, retry_after=refused.retry_after)

    def caller(request: Request) -> Identity | None:
        """The identity in the Bearer token, or None without one. A wrong token is 401; when the
        identity provider's keys cannot be fetched, VerifierUnavailable goes to the route's
        dependency, which decides (table 4.9)."""
        header = request.headers.get("Authorization", "")
        if not header:
            return None
        if not header.startswith("Bearer "):
            raise ServiceError("unauthorized", "Use a Bearer token.")
        return verified(header.removeprefix("Bearer ").strip())

    def verified(token: str) -> Identity:
        """The token checked by Firebase Authentication, one external call of the request line
        (4.2.5): a token it refuses is an answer, not a failure; keys it cannot fetch are the
        error class `keys`."""
        started = time.monotonic()
        try:
            who = verifier.verify(token)
        except InvalidToken as error:
            metrics.record_call("auth", started)
            raise ServiceError("unauthorized", "The ID token is not valid.") from error
        except VerifierUnavailable:
            metrics.record_call("auth", started, "keys")
            raise
        metrics.record_call("auth", started)
        return who

    def keys_unavailable(route: str) -> None:
        service.metrics.event("external_failure", dependency="auth", kind="keys", route=route)

    def identity(request: Request) -> Identity | None:
        """An optional token: without the provider's keys the call goes on as signed out, so no
        personal field is returned (table 4.9)."""
        try:
            return caller(request)
        except VerifierUnavailable:
            keys_unavailable("optional")
            return None

    def signed_in(request: Request) -> Identity:
        """A required token: without the provider's keys the answer is 503 with retry_after, and
        the client keeps the user signed in and tries again (table 4.9)."""
        try:
            who = caller(request)
        except VerifierUnavailable as error:
            keys_unavailable("required")
            raise ServiceError(
                "service_unavailable",
                "Sign-in cannot be checked right now.",
                retry_after=settings.service_retry_after_s,
            ) from error
        if who is None:
            raise ServiceError("unauthorized", "Sign in first.")
        return who

    def scheduled(request: Request) -> None:
        """NFR-SC-5: only Cloud Scheduler's OIDC token opens an internal route."""
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            raise ServiceError("unauthorized", "Cloud Scheduler's OIDC token is required.")
        try:
            scheduler.verify(header.removeprefix("Bearer ").strip())
        except InvalidToken as error:
            raise ServiceError("unauthorized", "The OIDC token is not valid.") from error

    Optional = Annotated[Identity | None, Depends(identity)]
    Required = Annotated[Identity, Depends(signed_in)]
    Scheduled = Annotated[None, Depends(scheduled)]

    health_route(app, service, settings)
    if settings.serves_public:
        public_routes(app, service, settings, rate_limit, Optional, Required)
    if settings.serves_internal:
        internal_routes(app, service, Scheduled)
    document.install(app)
    return app


def request_line(
    request: Request, status: int, started: float, record: metrics.RequestRecord
) -> dict:
    """The fields of the request line (4.2.5, C.8): the request id, the method, the path, the
    status and the duration; the client's version when the request names it (4.1.3); the post id
    of a check; and the external calls, one item per dependency, left out when there was none.
    Never an IP address, an email or a post's text."""
    trace = request.headers.get("X-Cloud-Trace-Context", "").split("/")[0]
    line = {
        "request_id": trace or uuid.uuid4().hex[:16],
        "method": request.method,
        "path": request.url.path,
        "status": status,
        "ms": round((time.monotonic() - started) * 1000),
    }
    version = client_version(request)
    if version is not None:
        line["client_version"] = version
    if record.post_id is not None:
        line["post_id"] = record.post_id
    calls = record.calls()
    if calls:
        line["calls"] = calls
    return line


def client_version(request: Request) -> str | None:
    """The client's version from X-Client-Version, cut to its first 64 characters (4.1.3), or None
    when the request does not name one."""
    version = request.headers.get("X-Client-Version")
    if version is None:
        return None
    return version[:CLIENT_VERSION_LOGGED]


def recognition_failures(request: Request) -> int | None:
    """The count in X-Client-Recognition-Failures (table 4.10, B.13), or None when the header is
    absent or its value is not a whole number from 1 to 99. A header sent on two lines is ignored
    like one line with both values: a proxy may join the lines, and the answer must not depend on
    whether one did."""
    values = request.headers.getlist("X-Client-Recognition-Failures")
    if len(values) != 1 or RECOGNITION_FAILURES.fullmatch(values[0]) is None:
        return None
    return int(values[0])


def report_recognition_failures(request: Request, events: metrics.Metrics) -> None:
    """Table 4.10: a post the extension cannot recognise never reaches the backend (B.13), so the
    client counts its failures and sends the count with its next request. One event
    `client_recognition_failures` with the count, and the client's version when the request names
    one, so a broken release shows; never an IP address."""
    count = recognition_failures(request)
    if count is None:
        return
    fields = {"count": count}
    version = client_version(request)
    if version is not None:
        fields["client_version"] = version
    events.event("client_recognition_failures", **fields)


def health_route(app: FastAPI, service: Service, settings: Settings) -> None:
    """GET /health, on both services: the startup probe of each (C.4)."""

    @app.get(
        "/health",
        response_model=models.Health,
        responses=error_answers(503),
        **operation("health", "ops", document.NO_TOKEN, "NFR-PF-5"),
    )
    def health():
        """4.1.9: 503 until the model is loaded, so the startup probe holds the instance back."""
        state = service.health()
        if not state["model_loaded"]:
            raise ServiceError(
                "service_unavailable",
                "The model is still loading.",
                retry_after=settings.service_retry_after_s,
            )
        return state


def public_routes(
    app: FastAPI, service: Service, settings: Settings, rate_limit, Optional, Required
) -> None:
    """The routes of the public service (4.1.3)."""

    def check_limit(request: Request) -> None:
        # 4.1.7: the checks and the word-level explanation (B.6) share one key per IP.
        key = f"checks__{client_ip(request)}"
        per_minute, per_day = settings.checks_per_minute, settings.checks_per_day
        rate_limit("checks", key, per_minute, per_day, "Too many checks.", daily_503=True)

    @app.post(
        "/checks",
        response_model=models.Check,
        response_model_exclude_unset=True,
        responses={**STILL_RUNNING, **error_answers(400, 401, 422, 429, 503)},
        **operation(
            "createCheck",
            "checks",
            document.OPTIONAL_TOKEN,
            "FR-CL-3",
            "FR-CL-5",
            "FR-RG-1",
            "FR-RG-2",
            "FR-RG-3",
            "FR-RG-4",
            "FR-RG-5",
            "FR-RG-6",
            "FR-VT-4",
            "NFR-PF-1",
            "NFR-PF-2",
        ),
    )
    def create_check(
        body: models.CheckRequest, who: Optional, request: Request, response: Response
    ):
        # 4.2.1: the limit T bounds the route end to end, the rate limit's transaction included.
        deadline = Deadline(settings.public_timeout_s)
        check_limit(request)
        record = CheckRequest(body.url, body.text, body.page_text, body.override_gate)
        check = service.check(record, who, deadline)
        response.status_code = 200 if check["status"] == "done" else 202
        if response.status_code == 202:
            response.headers["Location"] = f"/checks/{check['check_id']}"
            response.headers["Retry-After"] = "1"
        return check

    @app.get(
        "/checks/{check_id}",
        response_model=models.Check,
        response_model_exclude_unset=True,
        responses=error_answers(401, 404, 503),
        **operation("getCheck", "checks", document.OPTIONAL_TOKEN, "FR-CL-6"),
    )
    def get_check(check_id: str, who: Optional):
        return service.get_check(check_id, who)

    @app.get(
        "/posts/{post_id}",
        response_model=models.Result,
        responses=error_answers(400, 401, 404, 503),
        **operation("getPost", "posts", document.OPTIONAL_TOKEN, "FR-CL-2", "FR-RG-3", "FR-VT-5"),
    )
    def get_post(post_id: PostId, who: Optional):
        return service.get_post(post_id, who)

    @app.get(
        "/posts/{post_id}/history",
        response_model=models.History,
        responses=error_answers(400, 404, 503),
        **operation("getPostHistory", "posts", document.NO_TOKEN, "FR-HS-1", "FR-HS-2", "FR-HS-8"),
    )
    def get_history(post_id: PostId):
        return service.history(post_id)

    @app.get(
        "/audit/{day}",
        response_model=models.AuditDay,
        responses=error_answers(400, 404, 503),
        **operation("getAuditDay", "audit", document.NO_TOKEN, "FR-HS-7", "NFR-PR-6"),
    )
    def audit_day(day: Annotated[str, Path(pattern=r"^\d{4}-\d{2}-\d{2}$")]):
        return service.audit_day(day)

    @app.post(
        "/posts/{post_id}/vote",
        response_model=models.VoteResult,
        responses=error_answers(400, 401, 403, 404, 409, 429, 503),
        **operation(
            "votePost",
            "votes",
            document.REQUIRED_TOKEN,
            "FR-VT-1",
            "FR-VT-2",
            "FR-VT-3",
            "FR-VT-4",
            "FR-VT-5",
            "NFR-SC-1",
            "NFR-PF-3",
        ),
    )
    def vote(post_id: PostId, body: models.VoteRequest, who: Required):
        per_minute, per_day = settings.votes_per_minute, settings.votes_per_day
        rate_limit("votes", f"votes__{who.uid}", per_minute, per_day, "Too many votes.")
        return service.vote(post_id, body.vote, who)

    @app.get(
        "/posts/{post_id}/explanation",
        response_model=models.Explanation,
        responses=error_answers(400, 404, 429, 503),
        **operation("getExplanation", "posts", document.NO_TOKEN, "FR-VT-4"),
    )
    def explanation(post_id: PostId, request: Request):
        check_limit(request)
        return service.explanation(post_id)

    @app.post(
        "/posts/{post_id}/feedback",
        status_code=204,
        responses=error_answers(400, 401, 404, 429, 503),
        **operation("rateExplanation", "posts", document.OPTIONAL_TOKEN, "FR-CL-7", "NFR-PR-1"),
    )
    def rate_explanation(post_id: PostId, body: models.FeedbackRequest, who: Optional):
        # 4.1.7: counted per account, by the minute; an answer without a token is never written,
        # so not counted.
        if who is not None:
            per_minute = settings.feedback_per_minute
            key = f"feedback__{who.uid}"
            rate_limit("feedback", key, per_minute, None, "Too many answers.")
        service.rate_explanation(post_id, body.helpful, who)
        return Response(status_code=204)

    @app.post(
        "/posts/{post_id}/reports",
        status_code=204,
        responses=error_answers(400, 401, 404, 429, 503),
        **operation(
            "reportProblem", "posts", document.OPTIONAL_TOKEN, "FR-CL-8", "UC-14", "NFR-PR-1"
        ),
    )
    def report_problem(
        post_id: PostId, body: models.ReportRequest, who: Optional, request: Request
    ):
        per_minute, per_day = settings.reports_per_minute, settings.reports_per_day
        key = f"reports__{client_ip(request)}"
        rate_limit("reports", key, per_minute, per_day, "Too many reports.")
        service.report_problem(post_id, body.option, body.note)
        return Response(status_code=204)

    @app.get(
        "/me",
        response_model=models.User,
        responses=error_answers(401, 503),
        **operation("getMe", "account", document.REQUIRED_TOKEN, "NFR-PR-1", "NFR-SC-1"),
    )
    def get_me(who: Required):
        return service.me(who)

    @app.post(
        "/me/consent",
        status_code=204,
        responses=error_answers(400, 401, 503),
        **operation("recordConsent", "account", document.REQUIRED_TOKEN, "NFR-PR-1", "NFR-SC-1"),
    )
    def record_consent(body: models.ConsentRequest, who: Required):
        service.consent(body.version, who)
        return Response(status_code=204)

    @app.delete(
        "/me",
        status_code=204,
        responses=error_answers(401, 503),
        **operation(
            "deleteMe", "account", document.REQUIRED_TOKEN, "FR-VT-6", "FR-HS-5", "NFR-SC-1"
        ),
    )
    def delete_me(who: Required):
        service.delete_me(who)
        return Response(status_code=204)

    @app.get(
        "/me/votes",
        response_model=models.VoteList,
        responses=error_answers(401, 503),
        **operation("listMyVotes", "account", document.REQUIRED_TOKEN, "FR-VT-6", "NFR-SC-1"),
    )
    def my_votes(who: Required):
        return service.my_votes(who)

    @app.get(
        "/needs-votes",
        response_model=models.NeedsVotesList,
        responses=error_answers(400, 401, 503),
        **operation("listNeedsVotes", "posts", document.REQUIRED_TOKEN, "FR-OP-2", "FR-VT-5"),
    )
    def needs_votes(who: Required, limit: Annotated[int, Query(ge=1, le=50)] = 20):
        return service.needs_votes(limit)


def internal_routes(app: FastAPI, service: Service, Scheduled) -> None:
    """The routes Cloud Scheduler calls (UC-09, UC-10), behind its OIDC token (NFR-SC-5)."""

    @app.post(
        "/internal/recheck",
        response_model=models.RunSummary,
        response_model_exclude_unset=True,
        responses=error_answers(401, 409, 503),
        **operation(
            "runDailyRecheck",
            "internal",
            document.SCHEDULER_TOKEN,
            "FR-FC-5",
            "FR-CR-4",
            "FR-CR-5",
            "NFR-SC-5",
            internal=True,
        ),
    )
    def run_recheck(_: Scheduled):
        return service.recheck()

    @app.post(
        "/internal/chain/batch",
        response_model=models.RunSummary,
        response_model_exclude_unset=True,
        responses=error_answers(401, 409, 503),
        **operation(
            "runChainBatch",
            "internal",
            document.SCHEDULER_TOKEN,
            "FR-HS-6",
            "FR-HS-8",
            "NFR-PF-6",
            "NFR-SC-5",
            "NFR-SC-6",
            "NFR-PR-6",
            internal=True,
        ),
    )
    def run_chain_batch(_: Scheduled):
        return service.chain_batch()

    @app.post(
        "/internal/chain/daily",
        response_model=models.RunSummary,
        response_model_exclude_unset=True,
        responses=error_answers(400, 401, 409, 503),
        **operation(
            "runChainDaily",
            "internal",
            document.SCHEDULER_TOKEN,
            "FR-HS-6",
            "FR-HS-7",
            "NFR-PF-6",
            "NFR-SC-5",
            "NFR-SC-6",
            "NFR-PR-6",
            internal=True,
        ),
    )
    def run_chain_daily(_: Scheduled, day: OptionalDay = None):
        return service.chain_daily(day)
