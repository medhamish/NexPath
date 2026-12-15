# NexPath API

The product backend is **Python 3.11+**, **FastAPI**, and **PostgreSQL**. Legacy Express files remain as prototype reference and are not part of the Docker application path.

## Local development

### Run the complete local stack with Docker

From this directory, start the PostgreSQL database, run migrations, and bring up the API and canonical frontend:

```powershell
docker compose up --build
```

- Frontend: `http://localhost:8080`
- API and OpenAPI docs: `http://localhost:8000/docs`
- PostgreSQL: `localhost:5432`

The database is stored in the `nexpath-postgres` named volume. `docker compose down` stops the services and preserves database contents. Use `docker compose down -v` only when you intend to delete the local database.

The optional local model uses Ollama's `qwen3:4b-instruct-2507-q4_K_M` text model (about 2.5 GB). Its weights are downloaded once into the `nexpath-models` named volume; they are not committed to Git or copied into the application images. This enables the server-mediated AI Career Mentor and optional short-plan roadmap text drafting (bounded by `NEXPATH_ROADMAP_MODEL_TIMEOUT_SECONDS`; longer plans use deterministic copy immediately). To start the model and download the weights, set `NEXPATH_ENABLE_LOCAL_MODEL=1` in `.env`, then run:

```powershell
docker compose --profile ai up --build
```

The first model pull downloads about 2.5 GB and can take a while. Later starts reuse the volume. Mentor requests use only the context categories the learner selects, are limited to 8 per minute per session by default, and keep the latest 20 messages (10 exchanges) until the learner clears them or deletes all session data. Settings reports whether Ollama and the configured model are ready. The browser never receives the Ollama endpoint. Roadmap generation uses the model only to rewrite learner-facing text; skills, ordering, effort, and resource IDs remain validated by application code. If the model is unavailable or returns invalid content, roadmap generation uses the deterministic plan. To disable model features, set `NEXPATH_ENABLE_LOCAL_MODEL=0` and start without the `ai` profile.

The AI Mock Interviewer adds local voice input and spoken replies to the same `ai` profile. Its speech weights are downloaded once into `nexpath-voice-models`, separate from the Docker image and Git: [Whisper tiny.en](https://github.com/ggml-org/whisper.cpp/tree/master/models) (75 MiB, English STT) and [Piper Amy low](https://github.com/OHF-Voice/piper1-gpl) (about 61 MiB, English TTS). The voice service loads both small models once and keeps them warm for the container's lifetime so each spoken reply and transcript avoids model reload latency. Answer requests stream the next question as soon as the interviewer model finishes drafting it, so the browser can speak it while feedback generation completes. Mic recordings are capped at 15 MB, temporarily spooled only as required for transcription, then discarded; learners review the transcript before sending it. Typed answers work when speech models or browser microphone access are unavailable. Speech uploads and synthesized audio are available only through the authenticated API.

For a fresh setup, copy `.env.example` to `.env` before running Compose. The checked-in values are for private local development only.

### Run the API directly

1. Start PostgreSQL (Docker Compose is provided):

   ```powershell
   docker compose up -d postgres
   ```

   Or point `DATABASE_URL` at an existing PostgreSQL 14+ database.

2. Create and activate a Python virtual environment from this directory, then install the dependencies:

   ```powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r requirements-dev.txt
   Copy-Item .env.example .env
   ```

3. Apply database migrations and run the API:

   ```powershell
   alembic upgrade head
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```

   The API serves the canonical NexPath UI at `http://127.0.0.1:8000/` and the interactive OpenAPI documentation at `http://127.0.0.1:8000/docs`.

The `.env.example` credentials are for local development only. Do not reuse them outside a private development environment or commit real secrets.

For session retention, backup/restore, migration rollout, operational health checks, and release gates, follow [OPERATIONS.md](OPERATIONS.md). The model review set and human evaluation thresholds are in [evals/README.md](evals/README.md); run the full backend regression suite before release.

## Frontend API URL

The default frontend uses the API origin from the current page. When FastAPI serves the UI, no override is needed. If the UI is hosted separately during development, define `window.NEXPATH_API_BASE_URL` before the NexPath application script and include that exact origin in the API's comma-separated `CORS_ORIGINS` setting. Do not put model/provider keys in frontend configuration.

## Implemented API

State and resume-analysis routes require `Authorization: Bearer <token>`. Health, readiness, and read-only role catalog routes are public. Implemented application routes use the `/api/v1` prefix.

| Method | Route | Purpose |
|---|---|---|
| GET | `/api/v1/health` | Process liveness |
| GET | `/api/v1/ready` | PostgreSQL readiness |
| POST | `/api/v1/session` | Create an anonymous browser session |
| GET | `/api/v1/roles` | Read the versioned role and skill catalog |
| GET | `/api/v1/roles/resolve?query=...` | Resolve a role/domain query or return ambiguous choices |
| POST | `/api/v1/resumes/analyze` | Transient PDF/DOCX/TXT parsing and normalized evidence extraction |
| POST | `/api/v1/matches` | Deterministic required/preferred skill comparison |
| GET | `/api/v1/roadmaps/current?roleId=...` | Read the latest saved roadmap |
| GET | `/api/v1/roadmaps/history?roleId=...` | List roadmap versions |
| POST | `/api/v1/roadmaps/generate` | Generate and persist a timeline-aware draft |
| POST | `/api/v1/roadmaps/{planId}/accept` | Accept a draft plan |
| PATCH | `/api/v1/roadmaps/{planId}/steps/{stepId}` | Edit a draft step |
| PUT | `/api/v1/roadmaps/{planId}/steps/{stepId}/completion` | Save accepted-plan progress |
| GET | `/api/v1/mentor/status` | Check local provider/model readiness without exposing the endpoint |
| POST | `/api/v1/mentor/messages` | Send a bounded mentor message with selected context |
| DELETE | `/api/v1/mentor/conversation` | Clear the saved mentor conversation |
| POST | `/api/v1/interviews` | Start a server-managed mock interview |
| GET | `/api/v1/interviews` | List recent interview sessions |
| GET | `/api/v1/interviews/{id}` | Resume or review an interview |
| POST | `/api/v1/interviews/{id}/answers` | Submit one bounded answer and receive rubric feedback |
| POST | `/api/v1/interviews/{id}/answers/stream` | Submit an answer and stream the next question before full feedback finishes |
| DELETE | `/api/v1/interviews/{id}` | Delete an interview and its answers |
| GET | `/api/v1/interviews/status` | Check interviewer and local speech model status |
| POST | `/api/v1/speech/transcribe` | Transcribe ephemeral audio with local Whisper |
| POST | `/api/v1/speech/synthesize` | Generate spoken replies with local Piper |
| GET | `/api/v1/state` | Load allowlisted state for the session |
| PUT | `/api/v1/state/{key}` | Save one typed state value |
| DELETE | `/api/v1/state` | Delete all application state for the session |

Resume uploads are capped at 5 MB. The original file and raw text are processed in memory and are not stored or sent to a model; only the learner-reviewable normalized summary is saved. Provider settings and credentials are not valid state keys. The API returns errors as `{ "error": { "code", "message", "details" } }`.

Run automated tests from this directory with `python -m pytest tests` after installing `requirements-dev.txt`. The tests use an isolated SQLite database for route and contract checks; use PostgreSQL for migration and deployment verification.
