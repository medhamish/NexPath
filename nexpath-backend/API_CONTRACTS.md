# NexPath API contracts

The FastAPI models in `app/schemas.py` are the maintained Python definitions for request and response data. The live OpenAPI document at `/openapi.json` is the source for the routes that are implemented today. This file records the state semantics and the typed feature contracts being introduced in phases.

## API versioning

Implemented endpoints are under `/api/v1`. The API version is independent of the package release version and will only change when a breaking contract is introduced.

## Session and authorization

- `POST /api/v1/session` creates an anonymous session and returns `{ "token": "<64 lowercase hex characters>", "sessionId": "<UUID>" }`.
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
- A state value is limited to 100 KB. The path key is a typed allowlist; unknown keys are rejected.
- `ai` and `prefs` are not server state keys. Provider secrets are never accepted. Theme and reduced-motion preferences remain browser presentation settings.

## Timeline-aware roadmaps

- The profile's `weeklyHours` defaults to 5 and accepts 0.5–80. Learners may provide `targetDate` or `targetWeeks` (1–260), or omit both. Dates in the past and specifying both horizon fields are rejected.
- `POST /api/v1/roadmaps/generate` accepts `{ "roleId": "data-analyst" }` and saves a new draft version. Generation starts from missing required/preferred catalog skills and inserts prerequisites before dependent skills.
- A plan includes low/high effort minutes, estimated weeks, available horizon, fit status/message, generation mode, and stable resource catalog IDs. The service computes totals and constraints; a local model can only rewrite title/objective/completion text. Invalid or unavailable model output falls back to deterministic text.
- `POST /api/v1/roadmaps/{planId}/accept` accepts a draft. `PATCH /api/v1/roadmaps/{planId}/steps/{stepId}` edits draft copy or effort estimates. `PUT /api/v1/roadmaps/{planId}/steps/{stepId}/completion` records progress on an accepted plan.
- `GET /api/v1/roadmaps/current?roleId=...` reads the latest non-superseded plan; `GET /api/v1/roadmaps/history?roleId=...` returns saved versions. Replanning carries step completion state and timestamps forward when stable step IDs remain.
- Calendar tasks remain available through the `tasks` state key and are mirrored to `calendar_tasks`; roadmap-linked tasks must reference an existing plan step in the same anonymous session.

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
