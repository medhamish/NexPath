# NexPath API contracts

The FastAPI models in `app/schemas.py` are the maintained Python definitions for request and response data. The live OpenAPI document at `/openapi.json` is the source for the routes that are implemented today. This file records the state semantics and the typed feature contracts being introduced in phases.

## API versioning

Implemented endpoints are under `/api/v1`. The API version is independent of the package release version and will only change when a breaking contract is introduced.

## Session and authorization

- `POST /api/v1/session` creates an anonymous session and returns `{ "token": "<64 lowercase hex characters>", "sessionId": "<UUID>" }`.
- Anonymous sessions expire 90 days after creation. Expired bearer tokens receive `401`; an operator retention task deletes expired session rows and their related feature data.
- State, upload, and match routes require `Authorization: Bearer <token>`. The health checks and read-only catalog are public.
- PostgreSQL stores only the SHA-256 token hash. Keep the token in browser `sessionStorage`; never log it or store provider credentials in browser state.

## Role discovery and evidence analysis

- `GET /api/v1/roles` returns six stable role IDs, required/preferred skill IDs, prerequisites, aliases, and catalog source/version metadata.
- `GET /api/v1/roles/resolve?query=...` returns `resolved`, `ambiguous`, or `unmatched`; only resolved catalog IDs can be used for a comparison. Domain names are valid queries.
- `POST /api/v1/resumes/analyze` accepts one PDF, DOCX, or TXT multipart file up to 5 MB. The extractor operates in memory and returns a normalized summary plus bounded evidence snippets and confidence values; it does not persist or send the original file/raw text to a model. Scanned PDFs that lack extractable text return an actionable error.
- The uploaded file and extracted raw text are discarded after the analysis request. The normalized result remains in the learner session until the learner removes it or deletes saved state.
- `POST /api/v1/matches` accepts `{ "roleId": "data-analyst" }`. It compares the session's saved, editable evidence against canonical required and preferred skills. A learner with no resume gets a zero coverage score and explicit `not found in supplied evidence` entries.
- The score is rounded required-skill checklist coverage: `matched required skills / total required skills * 100`. Preferred skills do not change it. Unknown skill IDs are rejected from saved evidence and never counted.
- Learner-added evidence is tagged `source: "learner"`; resume detections retain a confidence and short sanitized excerpt. The learner can add/remove evidence before recomputing.

## State routes

- `GET /api/v1/state` returns the saved allowlisted state object for the current session. Unset keys are omitted.
- `PUT /api/v1/state/{key}` accepts `{ "value": <JSON> }` and returns `{ "ok": true, "key": "..." }`.
- `DELETE /api/v1/state` clears saved application state for the current session and returns `{ "ok": true }`.
- `GET /api/v1/export` downloads an authenticated JSON export containing saved state, all interview records, and all persisted roadmap versions. It is marked `Cache-Control: no-store`.
- A state value is limited to 100 KB. The path key is a typed allowlist; unknown keys are rejected.
- `ai` and `prefs` are not server state keys. Provider secrets are never accepted. Theme and reduced-motion preferences remain browser presentation settings.

## Timeline-aware roadmaps

- The profile's `weeklyHours` defaults to 5 and accepts 0.5–80. Learners may provide `targetDate` or `targetWeeks` (1–260), or omit both. Dates in the past and specifying both horizon fields are rejected.
- `POST /api/v1/roadmaps/generate` accepts `{ "roleId": "data-analyst" }` and saves a new draft version. Generation starts from missing required/preferred catalog skills and inserts prerequisites before dependent skills.
- A plan includes low/high effort minutes, estimated weeks, available horizon, fit status/message, generation mode, and stable resource catalog IDs. The service computes totals and constraints; a local model can only rewrite title/objective/completion text. Invalid or unavailable model output falls back to deterministic text.
- `POST /api/v1/roadmaps/{planId}/accept` accepts a draft. `PATCH /api/v1/roadmaps/{planId}/steps/{stepId}` edits draft copy or effort estimates. `PUT /api/v1/roadmaps/{planId}/steps/{stepId}/completion` records progress on an accepted plan.
- `GET /api/v1/roadmaps/current?roleId=...` reads the latest non-superseded plan; `GET /api/v1/roadmaps/history?roleId=...` returns saved versions. Replanning carries step completion state and timestamps forward when stable step IDs remain.
- Calendar tasks remain available through the `tasks` state key and are mirrored to `calendar_tasks`; roadmap-linked tasks must reference an existing plan step in the same anonymous session.

## AI Career Mentor

- `GET /api/v1/mentor/status` requires the anonymous session token and reports `disabled`, `unavailable`, `model_missing`, or `ready`. It reports the provider/model status and an actionable message without returning the configured local endpoint.
- `POST /api/v1/mentor/messages` accepts `{ "message": "...", "contextKeys": ["role", "skills", "roadmap"] }`. The message is limited to 1,500 characters; there can be no more than three distinct context keys. Context is opt-in per message. `role` sends a resolved catalog role, `skills` sends canonical names/status and a bounded comparison summary without evidence excerpts, and `roadmap` sends the current plan summary and up to eight next steps. Names, college, raw resume text, and evidence excerpts are never sent.
- The backend sends at most the latest eight conversation messages, caps prompt and generated output sizes, applies a 35-second default provider timeout, and permits eight requests per minute per session by default. Provider and validation failures are returned as safe typed errors; prompt text and provider response bodies are not logged.
- The response contains the answer, model/prompt/schema versions, selected context keys, and the bounded persisted conversation. The mentor history in the existing `mentorChat` state is limited to the latest 20 messages (10 exchanges), included in `/api/v1/state` export, and cleared by `DELETE /api/v1/mentor/conversation` or `DELETE /api/v1/state`.
- Mentor and voice request throttling is per API process and per anonymous session; multi-worker or multi-replica deployments need a shared rate-limit store or edge limit before exposure.
- `GET /api/v1/health` is process liveness and `/api/v1/ready` checks PostgreSQL. Authenticated `/api/v1/ops/metrics` reports in-memory per-route request counts and cumulative durations; `/api/v1/ops/version` reports the application and current Alembic revision. Metrics reset on process restart and are not a substitute for external monitoring.
- `NEXPATH_MODEL_PROVIDER` currently selects `ollama`; `NEXPATH_MODEL`, `OLLAMA_BASE_URL`, `NEXPATH_MODEL_TIMEOUT_SECONDS`, and `NEXPATH_MENTOR_REQUESTS_PER_MINUTE` are server-side settings. Do not add the Ollama endpoint or provider secrets to frontend configuration.

| Key | Shape / rule |
|---|---|
| `profile` | Required strings `name`, `college`, `degree`, `branch`, `year`, `gradYear`, `interests`, and `role`; `weeklyHours` defaults to 5 and accepts 0.5–80; optional `targetDate` or `targetWeeks` (1–260) may be supplied, but not both. |
| `resume` | Backend-extracted, learner-editable summary: `fileName`, `analyzedAt`, canonical `skills` by category, evidence list, section/contact booleans, word count, and catalog version. Raw resume text and files are not accepted or persisted by this route. |
| `match` | API comparison with canonical `roleId`, required and preferred matched/missing evidence, deterministic required coverage score, catalog version, and evidence fingerprint. Legacy prototype matches remain readable during migration. |
| `activity` | List of activity objects. |
| `notifsRead` | Boolean. |
| `skillRole` | One of the six current UI role names. |
| `roadmapDone` | Object keyed by the current roadmap step key. |
| `tasks` | List of calendar task objects. |
| `mentorChat` | List of chat messages. |
| `interview` | Current mock interview object or `null`. |

Errors use one envelope: `{ "error": { "code": "...", "message": "...", "details": [...] } }`. Validation details contain a field path and safe message, not the submitted value.

## Implemented analysis schemas

The active Pydantic schemas and analysis routes include:

- `SkillEvidence`: canonical `skillId`, name, evidence status, optional confidence and sanitized evidence snippet, and source (`resume` or `learner`).
- `ResumeAnalysis`: filename/time, canonical skills by category, editable evidence, section/contact checks, word count, and catalog version. It excludes raw resume text.
- `RoleSummary`: canonical role ID/title/domain, aliases, required/preferred skill definitions, prerequisites, catalog version, and source.
- `SkillMatch`: role ID/title, required and preferred matches/gaps, deterministic 0–100 required-skill coverage, and evidence fingerprint. It is not a hiring probability.

## Feature schemas for upcoming phases

These Pydantic models are shared design contracts; their feature endpoints and business logic will be added in later phases:

- `RoadmapPlan` / `RoadmapStep`: versioned role plan, weekly hours, optional target date, skill IDs, estimated effort, and completion criteria.
- `MentorRequest` / `MentorResponse`: bounded message and selected context keys; answer plus internal resource IDs and model ID.
- `InterviewSession` / `InterviewFeedback`: server-owned turn/status fields and bounded rubric feedback.

These upcoming feature schemas do not yet imply that their endpoints or business logic are implemented.
