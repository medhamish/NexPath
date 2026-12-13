# NexPath API contracts

The FastAPI models in `app/schemas.py` are the maintained Python definitions for request and response data. The live OpenAPI document at `/openapi.json` is the source for the routes that are implemented today. This file records the state semantics and the typed feature contracts being introduced in phases.

## API versioning

Implemented endpoints are under `/api/v1`. The API version is independent of the package release version and will only change when a breaking contract is introduced.

## Session and authorization

- `POST /api/v1/session` creates an anonymous session and returns `{ "token": "<64 lowercase hex characters>", "sessionId": "<UUID>" }`.
- Send the token as `Authorization: Bearer <token>` on every other `/api/v1` route.
- PostgreSQL stores only the SHA-256 token hash. Keep the token in browser `sessionStorage`; never log it or store provider credentials in browser state.

## State routes

- `GET /api/v1/state` returns the saved allowlisted state object for the current session. Unset keys are omitted.
- `PUT /api/v1/state/{key}` accepts `{ "value": <JSON> }` and returns `{ "ok": true, "key": "..." }`.
- `DELETE /api/v1/state` clears saved application state for the current session and returns `{ "ok": true }`.
- A state value is limited to 100 KB. The path key is a typed allowlist; unknown keys are rejected.
- `ai` and `prefs` are not server state keys. Provider secrets are never accepted. Theme and reduced-motion preferences remain browser presentation settings.

| Key | Shape / rule |
|---|---|
| `profile` | Required strings `name`, `college`, `degree`, `branch`, `year`, `gradYear`, `interests`, and `role`; `year` is one of the UI options and `gradYear` is checked against the current year. |
| `resume` | Browser-extracted summary: `fileName`, `analyzedAt`, `skills` by category, `sections`, `contact`, and optional `wordCount`. Raw resume text and files are not accepted or persisted by this route. |
| `match` | Transitional prototype result with `score` from 0–100, `role`, and optional `basis`; the role catalog and calculation will move to the API in Phase 1. |
| `activity` | List of activity objects. |
| `notifsRead` | Boolean. |
| `skillRole` | One of the six current UI role names. |
| `roadmapDone` | Object keyed by the current roadmap step key. |
| `tasks` | List of calendar task objects. |
| `mentorChat` | List of chat messages. |
| `interview` | Current mock interview object or `null`. |

Errors use one envelope: `{ "error": { "code": "...", "message": "...", "details": [...] } }`. Validation details contain a field path and safe message, not the submitted value.

## Feature schemas for upcoming phases

The Pydantic models below are shared design contracts; their feature endpoints will be added in later phases:

- `SkillEvidence`: canonical `skillId`, name, evidence status, optional confidence, and an optional evidence snippet.
- `ResumeAnalysis`: filename/time, categorized skill mentions, section/contact checks, and word count. It excludes raw resume text.
- `RoleSummary`: canonical role ID/title/domain plus catalog version.
- `SkillMatch`: role ID, deterministic 0–100 checklist coverage, matched/missing skill evidence, and catalog version. It is not a hiring probability.
- `RoadmapPlan` / `RoadmapStep`: versioned role plan, weekly hours, optional target date, skill IDs, estimated effort, and completion criteria.
- `MentorRequest` / `MentorResponse`: bounded message and selected context keys; answer plus internal resource IDs and model ID.
- `InterviewSession` / `InterviewFeedback`: server-owned turn/status fields and bounded rubric feedback.

These feature schemas do not yet imply that the feature endpoints or their business logic are implemented.
