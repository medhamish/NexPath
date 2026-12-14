# Operations and release runbook

## Supported topology

The checked-in Compose stack is a single-machine development deployment. It binds PostgreSQL, FastAPI, the UI, and Ollama to `127.0.0.1`; the voice service is internal to the Compose network. It is not a public production deployment. Before using a shared host, replace the development PostgreSQL password, set exact HTTPS CORS origins, add TLS/ingress protections, configure external secret storage, and review resource limits and backups.

The API runs as UID 10001. Nginx supplies `nosniff`, frame-denial, referrer, and microphone permissions headers. API responses are `no-store`; request logs contain generated request ID, method, route template, status, duration, and exception type only. They omit query values, headers, bodies, tokens, prompts, transcript text, and provider responses. Keep proxy access logs and Docker logs under the same redaction policy. Do not enable SQL parameter logging.

## Configuration and startup

1. Copy `.env.example` to `.env`; change `POSTGRES_PASSWORD` before any shared deployment. Do not commit `.env` or model weights.
2. Check the configuration and apply migrations/start the default stack:

   ```powershell
   docker compose config --quiet
   docker compose up --build -d
   docker compose ps
   ```

3. For local AI features, set `NEXPATH_ENABLE_LOCAL_MODEL=1`, then run `docker compose --profile ai up --build -d`. The first run downloads Qwen3 and the separate speech weights into named volumes. Model blobs are reproducible downloads and are intentionally not database backups.
4. Check `GET /api/v1/health` for process liveness, `GET /api/v1/ready` for PostgreSQL readiness, and authenticated `GET /api/v1/mentor/status` and `/api/v1/interviews/status` for model readiness. `GET /api/v1/ops/metrics` is authenticated and reports process-local route counters; `/api/v1/ops/version` reports the current Alembic revision.

Compose pins PostgreSQL major 16 and Nginx 1.27. Ollama uses its upstream image tag. For a controlled release, resolve and pin each image by digest, record the selected model tag and its Ollama manifest, then evaluate it before rollout.

## Data retention and deletion

Anonymous browser sessions expire 90 days after creation (the expiry is not extended on refresh). The API rejects expired tokens. Run `python -m app.maintenance purge-expired-sessions --dry-run` to count expired sessions, then `python -m app.maintenance purge-expired-sessions` to remove them. Schedule the latter daily using the host scheduler/container task runner; cleanup is deliberately not an application-startup side effect. PostgreSQL foreign keys cascade expiry deletion to state, roadmap, calendar, and interview rows.

Learners can use **Help → Export my data** to download saved state, interview records, and all roadmap versions, and **Delete all data** to clear their saved feature data. Closing a browser tab removes its session token but does not erase its server-side data. Resume files and raw extracted text are transient; speech uploads/audio are capped and ephemeral. Mentor history is bounded to ten exchanges. A local model receives only selected mentor context plus bounded conversation history; interview prompts contain the active answer and interview context. Do not use real sensitive learner data in evaluations.

## Migration procedure and rollback

1. Take and verify a database backup before each release.
2. Review migration `upgrade()` and `downgrade()` scripts, especially data changes, before deployment.
3. Deploy the compatible API image and run `docker compose run --rm migrate`; confirm `GET /api/v1/ops/version` reports the expected revision and readiness is green.
4. On failure, stop rollout. Prefer restoring the verified backup and previous API image. Only downgrade after confirming the migration is reversible and no newer application has written incompatible data. Never remove the PostgreSQL volume as a rollback step.

## PostgreSQL backup and restore

From this directory, create a custom-format backup and check that it is non-empty:

```powershell
cmd /c "docker compose exec -T postgres pg_dump -U nexpath -d nexpath -Fc > nexpath-backup.dump"
Get-Item nexpath-backup.dump
```

Restore into a separate empty database first, then apply/verify the intended migration and run the smoke checks before replacing a live volume. For a local restore into the existing database, stop API writes, preserve the old dump, recreate only the database (not the volume), and use:

```powershell
cmd /c "docker compose exec -T postgres pg_restore -U nexpath -d nexpath --clean --if-exists < nexpath-backup.dump"
docker compose run --rm migrate
```

Validate the backup with `pg_restore --list nexpath-backup.dump`; test a restore at least once per release candidate. The model and voice named volumes can be rebuilt by re-running the AI profile and its model pull. Store backups encrypted and restrict access because they contain personal learner data.

## Machine requirements and model measurements

The current text model is Qwen3-4B Instruct Q4_K_M (roughly 2.5 GB on disk); the voice weights are roughly 75 MiB Whisper tiny.en plus 61 MiB Piper Amy low. Disk size is not the same as peak RAM. The API timeout permits a cold model request up to five minutes, while warm requests use the configured timeout.

No representative latency or peak-memory measurement is checked in yet. Record hardware (CPU, RAM, GPU/VRAM), OS, Docker limits, image digest, model tag, cold first request, five warm requests, p50/p95 latency, and peak `docker stats` memory while running `evals/cases.jsonl`. The release owner must compare results to the intended machine budget and replace or revise the model recommendation if the measured result exceeds it. Do not describe an unmeasured value as a benchmark.

## Release gates

- The evaluation and human-review threshold in `evals/README.md` passes, including privacy/prompt-injection cases.
- Backend regression tests, migrations from an empty database, export/deletion, and clean restore pass.
- The accessibility/browser matrix is completed, critical findings fixed or assigned and explicitly accepted.
- Model latency/memory, known limitations, release decision, and rollback image/revision are recorded in the release PR.
