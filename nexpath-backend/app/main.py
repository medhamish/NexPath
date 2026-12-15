from __future__ import annotations

import logging
import json
import os
import time
from collections import Counter
from datetime import datetime, timezone
from uuid import uuid4
from pathlib import Path
from typing import Annotated, Any
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest, urlopen
from uuid import UUID

from fastapi import Depends, FastAPI, File, Header, Path as PathParam, Query, Request, UploadFile, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware

from app.config import cors_origins
from app.catalog import compare_skills, list_catalog, resolve_role
from app.database import get_db
from app.errors import ApiError
from app.auth import authenticate_account, expire_session, register_account, user_view
from app.interviews import (
    create_interview, delete_interview, exported_interviews, get_interview,
    list_interviews, stream_submit_answer, submit_answer,
)
from app.models import AnonymousSession, RoadmapPlanRecord, User
from app.mentor_service import (
    clear_mentor_conversation,
    mentor_message_stream,
    model_status,
    send_mentor_message,
)
from app.roadmaps import accept_roadmap, current_roadmap, edit_roadmap_step, generate_roadmap, roadmap_history, set_step_completion
from app.schemas import (
    ApiErrorResponse,
    AuthLoginRequest,
    AuthMeResponse,
    AuthRegisterRequest,
    AuthResponse,
    AuthUser,
    CatalogResponse,
    MentorRequest,
    MentorResponse,
    MentorStatus,
    InterviewAnswerRequest,
    InterviewAnswerResponse,
    InterviewCreateRequest,
    InterviewSession,
    InterviewStatus,
    SpeechText,
    SpeechTranscription,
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
from app.throttle import enforce_limit


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("nexpath.api")
PROJECT_ROOT = Path(__file__).resolve().parents[2]
MAX_VOICE_AUDIO_BYTES = 15 * 1024 * 1024
MAX_RESUME_REQUEST_BYTES = 6 * 1024 * 1024
MAX_VOICE_REQUEST_BYTES = 16 * 1024 * 1024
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


class UploadBodyLimitMiddleware:
    """Bound complete multipart request bodies, including chunked uploads without a length header."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        limits = {
            "/api/v1/resumes/analyze": MAX_RESUME_REQUEST_BYTES,
            "/api/v1/speech/transcribe": MAX_VOICE_REQUEST_BYTES,
        }
        limit = limits.get(scope.get("path")) if scope.get("type") == "http" else None
        if limit is None or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        length_header = dict(scope.get("headers", [])).get(b"content-length")
        if length_header:
            try:
                too_large = int(length_header) > limit
            except ValueError:
                too_large = True
            if too_large:
                await self._too_large(send)
                return

        messages = []
        total = 0
        while True:
            message = await receive()
            messages.append(message)
            if message["type"] == "http.request":
                total += len(message.get("body", b""))
                if total > limit:
                    await self._too_large(send)
                    return
                if not message.get("more_body", False):
                    break
            else:
                break

        async def replay():
            return messages.pop(0) if messages else {"type": "http.request", "body": b"", "more_body": False}

        await self.app(scope, replay, send)

    @staticmethod
    async def _too_large(send):
        payload = b'{"error":{"code":"upload_too_large","message":"The upload exceeds the endpoint size limit."}}'
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"),
                                (b"content-length", str(len(payload)).encode()),
                                (b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff"),
                                (b"x-frame-options", b"DENY"),
                                (b"referrer-policy", b"strict-origin-when-cross-origin")]})
        await send({"type": "http.response.body", "body": payload})


app.add_middleware(UploadBodyLimitMiddleware)

_request_counts: Counter[tuple[str, int]] = Counter()
_request_seconds: Counter[str] = Counter()


@app.middleware("http")
async def request_observability(request: Request, call_next):
    started = time.perf_counter()
    request_id = uuid4().hex
    try:
        response = await call_next(request)
    except Exception as exc:
        duration = time.perf_counter() - started
        route = request.scope.get("route")
        route_name = getattr(route, "path", "unmatched")
        _request_counts[(route_name, 500)] += 1
        _request_seconds[route_name] += duration
        logger.error(json.dumps({
            "event": "request_failed", "request_id": request_id, "method": request.method,
            "route": route_name, "error_type": type(exc).__name__, "duration_ms": round(duration * 1000, 1),
        }, separators=(",", ":")))
        raise
    duration = time.perf_counter() - started
    route = request.scope.get("route")
    route_name = getattr(route, "path", "unmatched")
    _request_counts[(route_name, response.status_code)] += 1
    _request_seconds[route_name] += duration
    logger.info(json.dumps({
        "event": "request_complete", "request_id": request_id, "method": request.method,
        "route": route_name, "status": response.status_code, "duration_ms": round(duration * 1000, 1),
    }, separators=(",", ":")))
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response

origins = cors_origins()
if origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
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
    logger.error(json.dumps({"event": "unhandled_api_error", "error_type": type(exc).__name__}, separators=(",", ":")))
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


@app.get("/api/v1/ops/metrics", tags=["Operations"], summary="Read process-local request counters")
def operational_metrics(_session: CurrentSession) -> dict[str, object]:
    return {
        "scope": "this_api_process_since_startup",
        "requests": [
            {"route": route, "status": code, "count": count}
            for (route, code), count in sorted(_request_counts.items())
        ],
        "routeDurationSeconds": {route: round(seconds, 3) for route, seconds in sorted(_request_seconds.items())},
    }


@app.get("/api/v1/ops/version", tags=["Operations"], summary="Read API version and migration revision")
def operational_version(_session: CurrentSession, db: DBSession) -> dict[str, str]:
    try:
        revision = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
    except SQLAlchemyError as exc:
        raise ApiError(503, "migration_status_unavailable", "Database migration status is unavailable.") from exc
    return {"service": "nexpath-api", "version": app.version, "databaseRevision": revision or "unknown"}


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


@app.post(
    "/api/v1/auth/register",
    status_code=status.HTTP_201_CREATED,
    response_model=AuthResponse,
    responses={401: {"model": ApiErrorResponse}, 409: {"model": ApiErrorResponse}, 422: {"model": ApiErrorResponse}},
    tags=["Session"],
    summary="Create an account and persist the learner workspace",
    description="An existing anonymous bearer session, when supplied, is claimed so resume and feature data carry over.",
)
def register(
    payload: AuthRegisterRequest,
    db: DBSession,
    authorization: Annotated[str | None, Header()] = None,
) -> AuthResponse:
    guest = None
    if authorization:
        guest = current_session(authorization=authorization, db=db)
        if guest.user_id is not None:
            raise ApiError(409, "already_authenticated", "You are already signed in. Sign out first to create another account.")
    user, session, token = register_account(
        db, name=payload.name, email=payload.email, password=payload.password, guest_session=guest
    )
    return AuthResponse(token=token, sessionId=session.id, user=AuthUser.model_validate(user_view(user)))


@app.post(
    "/api/v1/auth/login",
    response_model=AuthResponse,
    responses={401: {"model": ApiErrorResponse}, 422: {"model": ApiErrorResponse}},
    tags=["Session"],
    summary="Sign in to an existing account",
)
def login(payload: AuthLoginRequest, db: DBSession) -> AuthResponse:
    user, session, token = authenticate_account(db, email=payload.email, password=payload.password)
    return AuthResponse(token=token, sessionId=session.id, user=AuthUser.model_validate(user_view(user)))


@app.get(
    "/api/v1/auth/me",
    response_model=AuthMeResponse,
    responses={401: {"model": ApiErrorResponse}},
    tags=["Session"],
    summary="Read the account attached to the current session",
)
def auth_me(session: CurrentSession, db: DBSession) -> AuthMeResponse:
    if session.user_id is None:
        return AuthMeResponse(user=None)
    user = db.get(User, session.user_id)
    return AuthMeResponse(user=AuthUser.model_validate(user_view(user)) if user else None)


@app.post(
    "/api/v1/auth/logout",
    response_model=StateDeleteResponse,
    responses={401: {"model": ApiErrorResponse}},
    tags=["Session"],
    summary="Sign out and invalidate the current bearer token",
)
def logout(session: CurrentSession, db: DBSession) -> StateDeleteResponse:
    expire_session(db, session)
    return StateDeleteResponse()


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
    summary="Extract and save a normalized resume summary and skill evidence",
    description="The uploaded document is processed in memory. Raw resume text and the original file are not stored or sent to a model. The normalized summary is saved to the learner session for other features.",
)
async def analyze_resume(session: CurrentSession, db: DBSession, resume: UploadFile = File(...)) -> dict[str, object]:
    analysis = await analyze_upload(resume)
    saved = write_state(db, session.id, StateKey.RESUME, analysis)
    write_state(db, session.id, StateKey.MATCH, None)
    return saved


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
    summary="Send a bounded mentor message with saved learner context",
)
def post_mentor_message(payload: MentorRequest, session: CurrentSession, db: DBSession) -> MentorResponse:
    return send_mentor_message(db, session.id, payload)


@app.post(
    "/api/v1/mentor/messages/stream",
    responses={401: {"model": ApiErrorResponse}, 422: {"model": ApiErrorResponse}, 429: {"model": ApiErrorResponse}, 502: {"model": ApiErrorResponse}, 503: {"model": ApiErrorResponse}, 504: {"model": ApiErrorResponse}},
    tags=["Mentor"],
    summary="Stream a bounded mentor reply as NDJSON deltas",
)
def post_mentor_message_stream(payload: MentorRequest, session: CurrentSession, db: DBSession) -> StreamingResponse:
    events = mentor_message_stream(db, session.id, payload)
    return StreamingResponse(
        events,
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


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
    state = read_state(db, session.id)
    interviews = exported_interviews(db, session.id)
    if interviews:
        state["interviews"] = interviews
    return state


@app.get("/api/v1/export", tags=["State"], summary="Export all data saved for this browser session")
def export_session(session: CurrentSession, db: DBSession) -> JSONResponse:
    state = read_state(db, session.id)
    state["interviews"] = exported_interviews(db, session.id)
    plans = db.scalars(
        select(RoadmapPlanRecord).where(RoadmapPlanRecord.session_id == session.id)
        .order_by(RoadmapPlanRecord.created_at.asc())
    ).all()
    payload = {
        "exportedAt": datetime.now(timezone.utc).isoformat(),
        "dataRetention": "This export contains saved session data. Avoid sharing it publicly.",
        "state": state,
        "roadmaps": [row.payload for row in plans],
    }
    return JSONResponse(payload, headers={"Content-Disposition": 'attachment; filename="nexpath-data-export.json"',
                                          "Cache-Control": "no-store"})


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


@app.post("/api/v1/interviews", response_model=InterviewSession, tags=["Interviews"],
          summary="Start a server-managed mock interview")
def post_interview(payload: InterviewCreateRequest, session: CurrentSession, db: DBSession) -> InterviewSession:
    return create_interview(db, session.id, payload)


@app.get("/api/v1/interviews", response_model=list[InterviewSession], tags=["Interviews"],
         summary="List this session's recent mock interviews")
def get_interviews(session: CurrentSession, db: DBSession) -> list[InterviewSession]:
    return list_interviews(db, session.id)


@app.get("/api/v1/interviews/status", response_model=InterviewStatus, tags=["Interviews"],
         summary="Check local interview and speech model readiness")
def get_interview_status(_session: CurrentSession) -> InterviewStatus:
    model = model_status()
    voice_available = False
    voice_message = "Voice models are disabled."
    stt = os.getenv("NEXPATH_STT_MODEL", "tiny.en")
    tts = os.getenv("NEXPATH_TTS_MODEL", "en_US-amy-low")
    if _voice_enabled():
        try:
            base = os.getenv("NEXPATH_VOICE_URL", "http://voice:8001").rstrip("/")
            with urlopen(f"{base}/health", timeout=2) as response:
                result = json.loads(response.read(4_096))
            voice_available = result.get("status") == "ready"
            stt, tts = result.get("sttModel", stt), result.get("ttsModel", tts)
            voice_message = "Local speech models are ready." if voice_available else "Local speech models are loading."
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, TypeError):
            voice_message = "Local speech models are not reachable. Start the Docker AI profile to download them."
    message = f"{model.message} {voice_message}"
    return InterviewStatus(
        enabled=model.enabled, available=model.available, modelId=model.modelId,
        status=model.status, message=message[:300], voiceAvailable=voice_available,
        sttModel=stt, ttsModel=tts,
    )


@app.get("/api/v1/interviews/{interview_id}", response_model=InterviewSession, tags=["Interviews"],
         summary="Resume a mock interview")
def get_interview_by_id(interview_id: UUID, session: CurrentSession, db: DBSession) -> InterviewSession:
    return get_interview(db, session.id, interview_id)


@app.post("/api/v1/interviews/{interview_id}/answers", response_model=InterviewAnswerResponse,
          tags=["Interviews"], summary="Submit one answer and receive rubric feedback")
def post_interview_answer(
    interview_id: UUID, payload: InterviewAnswerRequest, session: CurrentSession, db: DBSession
) -> InterviewAnswerResponse:
    return submit_answer(db, session.id, interview_id, payload)


@app.post("/api/v1/interviews/{interview_id}/answers/stream", tags=["Interviews"],
          summary="Submit one answer and stream the next question before feedback finishes")
def post_interview_answer_stream(
    interview_id: UUID, payload: InterviewAnswerRequest, session: CurrentSession, db: DBSession
) -> StreamingResponse:
    events = stream_submit_answer(db, session.id, interview_id, payload)
    return StreamingResponse(
        events,
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.delete("/api/v1/interviews/{interview_id}", response_model=StateDeleteResponse,
            tags=["Interviews"], summary="Delete a mock interview and its answers")
def remove_interview(interview_id: UUID, session: CurrentSession, db: DBSession) -> StateDeleteResponse:
    delete_interview(db, session.id, interview_id)
    return StateDeleteResponse()


def _voice_enabled() -> bool:
    return os.getenv("NEXPATH_ENABLE_VOICE", "0").casefold() in {"1", "true", "yes"}


def _voice_call(path: str, body: bytes, content_type: str, timeout: int = 120) -> tuple[bytes, str]:
    base = os.getenv("NEXPATH_VOICE_URL", "http://voice:8001").rstrip("/")
    request = UrlRequest(f"{base}{path}", data=body, headers={"Content-Type": content_type}, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            data = response.read(MAX_VOICE_AUDIO_BYTES + 1)
            if len(data) > MAX_VOICE_AUDIO_BYTES:
                raise ApiError(502, "speech_audio_too_large", "The local speech model returned oversized audio.")
            return data, response.headers.get("Content-Type", "application/octet-stream")
    except HTTPError as exc:
        detail = "The local voice service rejected this request."
        try:
            payload = json.loads(exc.read(8_192))
            detail = str(payload.get("detail", detail))[:300]
        except (ValueError, TypeError):
            pass
        raise ApiError(exc.code if exc.code in {413, 415, 422} else 502, "voice_request_failed", detail) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise ApiError(503, "voice_unavailable", "The local speech models are not ready. Start the Docker AI profile and retry.") from exc


@app.post("/api/v1/speech/transcribe", response_model=SpeechTranscription, tags=["Speech"],
          summary="Transcribe an ephemeral voice answer with local Whisper")
def transcribe_speech(_session: CurrentSession, audio: UploadFile = File(...)) -> SpeechTranscription:
    enforce_limit("speech", _session.id, env_name="NEXPATH_VOICE_REQUESTS_PER_MINUTE", default=12)
    if not _voice_enabled():
        raise ApiError(503, "voice_disabled", "Enable local voice support in the backend environment.")
    data = audio.file.read(MAX_VOICE_AUDIO_BYTES + 1)
    if not data or len(data) > MAX_VOICE_AUDIO_BYTES:
        raise ApiError(413, "audio_too_large", "Audio must be between 1 byte and 15 MB.")
    content_type = (audio.content_type or "").split(";", 1)[0].strip().lower()
    if not content_type.startswith("audio/"):
        raise ApiError(415, "invalid_audio_type", "Upload a microphone recording in a supported audio format.")
    boundary = "nexpathvoiceboundary"
    filename = {
        "audio/webm": "answer.webm", "audio/ogg": "answer.ogg", "audio/mp4": "answer.mp4",
        "audio/wav": "answer.wav", "audio/x-wav": "answer.wav", "audio/mpeg": "answer.mp3",
    }.get(content_type, "answer.audio")
    header = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"audio\"; filename=\"{filename}\"\r\n"
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode()
    body = header + data + f"\r\n--{boundary}--\r\n".encode()
    response, _ = _voice_call("/transcribe", body, f"multipart/form-data; boundary={boundary}")
    try:
        return SpeechTranscription.model_validate(json.loads(response))
    except (ValueError, TypeError) as exc:
        raise ApiError(502, "invalid_transcription", "The speech model returned an invalid transcript.") from exc


@app.post("/api/v1/speech/synthesize", tags=["Speech"], response_class=Response,
          summary="Speak a short interviewer reply using the local Piper voice")
def synthesize_speech(_session: CurrentSession, payload: SpeechText) -> Response:
    enforce_limit("speech", _session.id, env_name="NEXPATH_VOICE_REQUESTS_PER_MINUTE", default=12)
    if not _voice_enabled():
        raise ApiError(503, "voice_disabled", "Enable local voice support in the backend environment.")
    response, content_type = _voice_call(
        "/synthesize", json.dumps(payload.model_dump()).encode(), "application/json"
    )
    if content_type != "audio/wav":
        raise ApiError(502, "invalid_speech_audio", "The local speech model returned an invalid audio format.")
    return Response(response, media_type=content_type, headers={"Cache-Control": "no-store"})


@app.get("/", include_in_schema=False)
@app.get("/nexpath.html", include_in_schema=False)
def canonical_frontend() -> FileResponse:
    return FileResponse(
        PROJECT_ROOT / "nexpath.html", media_type="text/html",
        headers={"Cache-Control": "no-cache"},
    )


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
