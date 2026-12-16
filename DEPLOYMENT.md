# Deploying NexPath (Render + Neon)

This setup deploys the FastAPI backend and the `nexpath.html` frontend as a single Render web service, with Neon Postgres.

## 1) Create the database (Neon)
1. Create a Neon project/database (free tier) and copy the connection string.
2. Make sure it is a Postgres URL. The app accepts `postgres://...` or `postgresql://...` and normalizes it for SQLAlchemy/psycopg.

## 2) Deploy the app (Render)
Option A (Blueprint): connect the repo in Render and use `render.yaml`.
Option B (Manual): create a **Web Service** from this repo.
- Runtime: Docker
- Dockerfile: `nexpath-backend/Dockerfile`
- Build context: repository root (`.`)
- Health check path: `/api/v1/health`

Set environment variables:
- `DATABASE_URL` = your Neon connection string (secret)
- `NEXPATH_ENABLE_LOCAL_MODEL` = `0` (default for public cloud)
- `NEXPATH_ENABLE_VOICE` = `0`

The container start command runs `alembic upgrade head` and then starts Uvicorn (see `nexpath-backend/start.sh`).

## 3) Using your local AI from the cloud deploy (your chosen mode)
This works by pointing the cloud app at a *reachable* Ollama endpoint you run locally. It requires your local machine to be on and reachable.

1. Run Ollama locally and pull the model:
   - `ollama pull qwen3:4b-instruct-2507-q4_K_M`
2. Expose Ollama securely (recommended: a tunnel such as Cloudflare Tunnel / ngrok) so the Render service can reach it over HTTPS. Do not expose Ollama directly without protection.
3. In Render env vars set:
   - `NEXPATH_ENABLE_LOCAL_MODEL=1`
   - `NEXPATH_MODEL_PROVIDER=ollama`
   - `NEXPATH_MODEL=qwen3:4b-instruct-2507-q4_K_M`
   - `OLLAMA_BASE_URL=https://<your-tunnel-host>`
4. Redeploy/restart the service.

Notes / limitations:
- The cloud server must be able to reach `OLLAMA_BASE_URL`. `http://127.0.0.1:11434` only works for local development.
- If your machine/tunnel is off, AI features return "unavailable" but the rest of the app still works.
- Voice remains local-only in this setup (`NEXPATH_ENABLE_VOICE=0`); the Whisper/Piper stack is not suited to free web tiers.
- Never put provider keys in the browser. `OLLAMA_BASE_URL` is server-side only.

## 4) Local Docker (unchanged)
For fully local AI (model + voice): `docker compose --profile ai up --build` from `nexpath-backend/`.