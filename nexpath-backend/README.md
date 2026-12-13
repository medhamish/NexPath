# NexPath API

The product backend is **Python 3.11+**, **FastAPI**, and **PostgreSQL**. The old Express files are retained only as migration reference until the Phase 0 API and frontend integration are complete.

## Local development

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
| GET | `/api/v1/state` | Load allowlisted state for the session |
| PUT | `/api/v1/state/{key}` | Save one typed state value |
| DELETE | `/api/v1/state` | Delete all application state for the session |

Resume uploads are capped at 5 MB. The original file and raw text are processed in memory and are not stored or sent to a model; only the learner-reviewable normalized summary is saved. Provider settings and credentials are not valid state keys. The API returns errors as `{ "error": { "code", "message", "details" } }`.

Run automated tests from this directory with `python -m pytest tests` after installing `requirements-dev.txt`. The tests use an isolated SQLite database for route and contract checks; use PostgreSQL for migration and deployment verification.
