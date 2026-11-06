"""CrowdTrust API v1 (docs/api/openapi.yaml). Run: uvicorn backend.main:app --reload"""

from typing import Annotated

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from starlette.exceptions import HTTPException

from . import models
from .auth import FirebaseVerifier, Identity, InvalidToken, Verifier
from .errors import ApiError
from .pipeline import Pipeline
from .service import Service
from .settings import Settings
from .store import MemoryStore


def create_app(
    settings: Settings | None = None,
    verifier: Verifier | None = None,
    store: MemoryStore | None = None,
    pipeline: Pipeline | None = None,
) -> FastAPI:
    settings = settings or Settings()
    verifier = verifier or FirebaseVerifier(settings.firebase_project_id)
    service = Service(settings, store or MemoryStore(), pipeline or Pipeline())

    app = FastAPI(title="CrowdTrust API", version="1.3.0")
    app.state.service = service
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Location", "Retry-After"],
    )

    @app.exception_handler(ApiError)
    async def api_error(_: Request, error: ApiError):
        headers = {"Retry-After": str(error.retry_after)} if error.retry_after else None
        return JSONResponse(error.body(), status_code=error.status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, error: RequestValidationError):
        return await api_error(_, ApiError(400, "invalid_request", "The request is malformed."))

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, error: HTTPException):
        if error.status_code == 404:
            return await api_error(_, ApiError(404, "not_found", "No such path."))
        return JSONResponse({"detail": error.detail}, status_code=error.status_code)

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

    Optional = Annotated[Identity | None, Depends(identity)]
    Required = Annotated[Identity, Depends(signed_in)]

    def client_ip(request: Request) -> str:
        forwarded = request.headers.get("X-Forwarded-For", "")
        return forwarded.split(",")[0].strip() or (request.client.host if request.client else "")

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

    return app


app = create_app()
