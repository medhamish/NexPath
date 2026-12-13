from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, FastAPI, File, Path as PathParam, Query, Request, UploadFile, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware

from app.config import cors_origins
from app.catalog import compare_skills, list_catalog, resolve_role
from app.database import get_db
from app.errors import ApiError
from app.models import AnonymousSession
from app.mentor_service import clear_mentor_conversation, model_status, send_mentor_message
from app.roadmaps import accept_roadmap, current_roadmap, edit_roadmap_step, generate_roadmap, roadmap_history, set_step_completion
from app.schemas import (
    ApiErrorResponse,
    CatalogResponse,
    MentorRequest,
    MentorResponse,
    MentorStatus,
    RoadmapCompletionRequest,
    RoadmapGenerateRequest,
    RoadmapPlan,
    RoadmapStepEditRequest,
    ResumeAnalysis,
    RoleResolution,
    SessionCreateResponse,
    SkillMatch,
    SkillMatchRequest,
    StateDeleteResponse,
    StateKey,
    StatePutResponse,
    StateSnapshot,
    StateValueRequest,
)
from app.security import current_session, issue_session
from app.state import clear_state, read_state, write_state
from app.resume_parser import analyze_upload


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("nexpath.api")
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DBSession = Annotated[Session, Depends(get_db)]
CurrentSession = Annotated[AnonymousSession, Depends(current_session)]

app = FastAPI(
    title="NexPath API",
    version="0.1.0",
    description=(
        "NexPath's versioned API. Anonymous sessions keep learner data private to one browser session. "
        "Provider credentials are never accepted by this API."
    ),
)

origins = cors_origins()
if origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )


@app.exception_handler(ApiError)
async def handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message, "details": exc.details}},
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    details = [
        {"path": ".".join(str(part) for part in error.get("loc", ())), "message": error["msg"]}
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"error": {"code": "validation_error", "message": "Request validation failed.", "details": details}},
    )


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    messages = {404: "Resource not found.", 405: "Method not allowed."}
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": "http_error", "message": messages.get(exc.status_code, "Request failed.")}},
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled API error", exc_info=exc)
    return JSONResponse(
        status_code=500,
        content={"error": {"code": "internal_error", "message": "Something went wrong."}},
    )


@app.get("/api/v1/health", tags=["Operations"], summary="Liveness check")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/ready", tags=["Operations"], summary="Readiness and database check")
def ready(db: DBSession) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        logger.warning("Database readiness check failed: %s", type(exc).__name__)
        raise ApiError(503, "not_ready", "The database is not available.") from exc
    return {"status": "ready", "database": "connected"}


@app.post(
    "/api/v1/session",
    status_code=status.HTTP_201_CREATED,
    response_model=SessionCreateResponse,
    responses={422: {"model": ApiErrorResponse}, 500: {"model": ApiErrorResponse}},
    tags=["Session"],
    summary="Create an anonymous browser session",
)
def create_session(db: DBSession) -> SessionCreateResponse:
    token, session_id = issue_session(db)
    return SessionCreateResponse(token=token, sessionId=session_id)


@app.get(
    "/api/v1/roles",
    response_model=CatalogResponse,
    tags=["Analysis"],
    summary="Read the canonical role and skill catalog",
)
def get_catalog() -> dict[str, object]:
    return list_catalog()


@app.get(
    "/api/v1/roles/resolve",
    response_model=RoleResolution,
    tags=["Analysis"],
    summary="Resolve free-text target role to catalog role IDs",
)
def get_role_resolution(query: Annotated[str, Query(max_length=120)] = "") -> dict[str, object]:
    return resolve_role(query)


@app.post(
    "/api/v1/resumes/analyze",
    response_model=ResumeAnalysis,
    responses={401: {"model": ApiErrorResponse}, 413: {"model": ApiErrorResponse}, 415: {"model": ApiErrorResponse}, 422: {"model": ApiErrorResponse}},
    tags=["Analysis"],
    summary="Extract a transient resume summary and skill evidence",
    description="The uploaded document is processed in memory. Raw resume text and the original file are not stored or sent to a model.",
)
async def analyze_resume(_session: CurrentSession, resume: UploadFile = File(...)) -> dict[str, object]:
    return await analyze_upload(resume)


@app.post(
    "/api/v1/matches",
    response_model=SkillMatch,
    responses={401: {"model": ApiErrorResponse}, 422: {"model": ApiErrorResponse}},
    tags=["Analysis"],
    summary="Compare saved learner evidence with a canonical role",
    description="Required-skill coverage is deterministic and does not predict hiring outcomes. An empty evidence set is valid for role-only exploration.",
)
def create_skill_match(payload: SkillMatchRequest, session: CurrentSession, db: DBSession) -> dict[str, object]:
    state = read_state(db, session.id)
    resume = state.get("resume") or {}
    try:
        return compare_skills(payload.roleId, resume.get("evidence", []))
    except KeyError as exc:
        raise ApiError(422, "unknown_role", "Choose a role from the NexPath catalog.") from exc


@app.get(
    "/api/v1/roadmaps/current",
    response_model=RoadmapPlan | None,
    responses={401: {"model": ApiErrorResponse}},
    tags=["Roadmaps"],
    summary="Read the latest roadmap version for a role",
)
def get_current_roadmap(
    role_id: Annotated[str, Query(alias="roleId", min_length=1, max_length=80)],
    session: CurrentSession,
    db: DBSession,
) -> dict[str, object] | None:
    return current_roadmap(db, session.id, role_id)


@app.get(
    "/api/v1/roadmaps/history",
    response_model=list[RoadmapPlan],
    responses={401: {"model": ApiErrorResponse}},
    tags=["Roadmaps"],
    summary="List saved roadmap versions for a role",
)
def get_roadmap_history(
    role_id: Annotated[str, Query(alias="roleId", min_length=1, max_length=80)],
    session: CurrentSession,
    db: DBSession,
) -> list[dict[str, object]]:
    return roadmap_history(db, session.id, role_id)


@app.post(
    "/api/v1/roadmaps/generate",
    response_model=RoadmapPlan,
    responses={401: {"model": ApiErrorResponse}, 422: {"model": ApiErrorResponse}},
    tags=["Roadmaps"],
    summary="Generate and persist a timeline-constrained roadmap draft",
)
def post_generate_roadmap(
    payload: RoadmapGenerateRequest,
    session: CurrentSession,
    db: DBSession,
) -> dict[str, object]:
    return generate_roadmap(db, session, payload.roleId)


@app.post(
    "/api/v1/roadmaps/{plan_id}/accept",
    response_model=RoadmapPlan,
    responses={401: {"model": ApiErrorResponse}, 404: {"model": ApiErrorResponse}, 409: {"model": ApiErrorResponse}},
    tags=["Roadmaps"],
    summary="Accept a draft roadmap version",
)
def post_accept_roadmap(plan_id: UUID, session: CurrentSession, db: DBSession) -> dict[str, object]:
    return accept_roadmap(db, session.id, plan_id)


@app.patch(
    "/api/v1/roadmaps/{plan_id}/steps/{step_id}",
    response_model=RoadmapPlan,
    responses={401: {"model": ApiErrorResponse}, 404: {"model": ApiErrorResponse}, 409: {"model": ApiErrorResponse}, 422: {"model": ApiErrorResponse}},
    tags=["Roadmaps"],
    summary="Edit a draft roadmap step",
)
def patch_roadmap_step(
    plan_id: UUID,
    step_id: Annotated[str, PathParam(min_length=1, max_length=100)],
    payload: RoadmapStepEditRequest,
    session: CurrentSession,
    db: DBSession,
) -> dict[str, object]:
    return edit_roadmap_step(db, session.id, plan_id, step_id, payload)


@app.put(
    "/api/v1/roadmaps/{plan_id}/steps/{step_id}/completion",
    response_model=RoadmapPlan,
    responses={401: {"model": ApiErrorResponse}, 404: {"model": ApiErrorResponse}, 409: {"model": ApiErrorResponse}},
    tags=["Roadmaps"],
    summary="Persist roadmap step completion",
)
def put_roadmap_completion(
    plan_id: UUID,
    step_id: Annotated[str, PathParam(min_length=1, max_length=100)],
    payload: RoadmapCompletionRequest,
    session: CurrentSession,
    db: DBSession,
) -> dict[str, object]:
    return set_step_completion(db, session.id, plan_id, step_id, payload.completed)


@app.get(
    "/api/v1/mentor/status",
    response_model=MentorStatus,
    responses={401: {"model": ApiErrorResponse}},
    tags=["Mentor"],
    summary="Check whether the configured local mentor model is ready",
)
def get_mentor_status(_session: CurrentSession) -> MentorStatus:
    return model_status()


@app.post(
    "/api/v1/mentor/messages",
    response_model=MentorResponse,
    responses={401: {"model": ApiErrorResponse}, 422: {"model": ApiErrorResponse}, 429: {"model": ApiErrorResponse}, 502: {"model": ApiErrorResponse}, 503: {"model": ApiErrorResponse}, 504: {"model": ApiErrorResponse}},
    tags=["Mentor"],
    summary="Send a bounded mentor message with learner-selected context",
)
def post_mentor_message(payload: MentorRequest, session: CurrentSession, db: DBSession) -> MentorResponse:
    return send_mentor_message(db, session.id, payload)


@app.delete(
    "/api/v1/mentor/conversation",
    response_model=StateDeleteResponse,
    responses={401: {"model": ApiErrorResponse}},
    tags=["Mentor"],
    summary="Clear saved mentor conversation history",
)
def delete_mentor_conversation(session: CurrentSession, db: DBSession) -> StateDeleteResponse:
    clear_mentor_conversation(db, session.id)
    return StateDeleteResponse()


@app.get(
    "/api/v1/state",
    response_model=StateSnapshot,
    responses={401: {"model": ApiErrorResponse}},
    tags=["State"],
    summary="Load saved learner state",
    description="Returns the allowlisted JSON state keys for the authenticated browser session.",
)
def get_state(session: CurrentSession, db: DBSession) -> dict[str, Any]:
    return read_state(db, session.id)


@app.put(
    "/api/v1/state/{key}",
    response_model=StatePutResponse,
    responses={401: {"model": ApiErrorResponse}, 422: {"model": ApiErrorResponse}},
    tags=["State"],
    summary="Save one allowlisted learner state value",
)
def put_state(
    key: Annotated[StateKey, PathParam(description="Allowlisted state key. Provider settings are not accepted.")],
    payload: StateValueRequest,
    session: CurrentSession,
    db: DBSession,
) -> StatePutResponse:
    write_state(db, session.id, key, payload.value)
    return StatePutResponse(key=key)


@app.delete(
    "/api/v1/state",
    response_model=StateDeleteResponse,
    responses={401: {"model": ApiErrorResponse}},
    tags=["State"],
    summary="Delete all saved learner state for this session",
)
def delete_state(session: CurrentSession, db: DBSession) -> StateDeleteResponse:
    clear_state(db, session.id)
    return StateDeleteResponse()


@app.get("/", include_in_schema=False)
@app.get("/nexpath.html", include_in_schema=False)
def canonical_frontend() -> FileResponse:
    return FileResponse(PROJECT_ROOT / "nexpath.html", media_type="text/html")


@app.get("/index.html", include_in_schema=False)
@app.get("/dashboard.html", include_in_schema=False)
def legacy_frontend_redirect() -> RedirectResponse:
    return RedirectResponse(url="/nexpath.html", status_code=status.HTTP_307_TEMPORARY_REDIRECT)


@app.get("/{legacy_path:path}", include_in_schema=False)
def not_a_product_route(legacy_path: str) -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content={"error": {"code": "not_found", "message": "This NexPath resource does not exist."}},
    )
