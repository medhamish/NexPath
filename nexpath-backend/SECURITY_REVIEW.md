# Phase 5 security and privacy review

Review scope: the anonymous-session API, PostgreSQL state, resume/audio uploads, local model calls, browser storage, Docker topology, export, and deletion. Review is limited to this repository and local development topology; it is not a penetration test or production certification.

## Findings and disposition

| Finding | Disposition | Evidence / owner |
|---|---|---|
| Anonymous sessions and saved rows had no expiry policy. | Addressed: sessions expire 90 days after creation; expired tokens are rejected; `app.maintenance` supports a dry run and purge; database cascades remove child feature rows. | Migration `0004_session_expiry`; schedule the purge daily. **Owner: deployment operator** |
| Export missed relational roadmaps and older interviews. | Addressed: authenticated `GET /api/v1/export` includes state, all interviews, and every stored roadmap version, with `no-store`. | `tests/test_api.py`; API schema docs. |
| Request logs and uncaught error logs could expose implementation details if exception text/body were added. | Addressed: request logs use a generated request ID and route template, status, timing, and error type only; generic exception logging omits exception text/traceback. No request body, query, headers, bearer token, prompts, transcript, or provider response is logged. | API middleware and global handler. Re-review before adding diagnostic logging. **Owner: backend maintainers** |
| Large/chunked resume or speech requests could consume temporary disk/memory before feature-level validation. | Addressed: ASGI upload middleware caps full multipart bodies at 6 MiB for resume and 16 MiB for speech, including requests without a Content-Length; feature limits remain 5 MiB and 15 MiB. Nginx proxy cap is 16 MiB. | `test_upload_body_limit_rejects_oversized_request_before_parsing`; `nginx.conf`. |
| Expensive model calls had no voice throttle; existing limits lived in process memory. | Addressed for local single-process use: speech calls have configurable per-session minute limits. Mentor and voice limits are still process-local. | `NEXPATH_VOICE_REQUESTS_PER_MINUTE`; `app/throttle.py`. **Tracked before horizontal scaling: add shared rate limiter/edge controls; owner: backend/platform** |
| Local development database credentials and container ports could be reused/exposed on all interfaces. | Addressed by loopback-only port binds and explicit development-only credential warning. | Compose defaults bind to `127.0.0.1`. **Owner: deployment operator** must replace defaults, add TLS, external secrets, and firewall/ingress limits before shared deployment. |
| Learners did not see retention/model-context details in the product. | Addressed with Help copy describing 90-day expiry, export, deletion, browser-tab token behavior, and selected mentor context vs. interviewer answer processing. | `nexpath.html`. |

## Existing controls confirmed

- Bearer tokens are 256-bit random values; only SHA-256 token hashes are stored. Feature queries scope data by session ID.
- CORS is disabled unless explicit origins are configured; credentials are not enabled. PATCH is included for the roadmap edit API.
- Resume file type/size, extracted text, DOCX expansion, state size, schema shape, and model output are bounded. Original resumes and raw text are not stored or supplied to the model.
- Voice input is authenticated, audio-type/size checked, rate limited, locally transcribed, and discarded after use. The browser presents a transcript for review before submitting it.
- Mentor context is opt-in; candidate-provided text is marked untrusted in prompts. Fixed schemas and server validation constrain model output; roadmap skills/effort/order stay server authoritative.
- The voice service has no host port mapping. The API image runs as a non-root UID. API responses are not cached.

## Remaining release risks

1. Schedule and verify expired-session cleanup. Expiry blocks access immediately, but physical row deletion only occurs when the maintenance command runs.
2. Use a shared rate limiter or edge-level limits before adding API workers/replicas; current counters do not coordinate between processes.
3. The default Compose passwords and HTTP endpoints are for loopback development only. A public or shared deployment needs TLS, secret rotation/storage, access controls, backup encryption, and a deployment-specific threat review.
4. PDF/DOCX parsing is bounded but no malware scanner or sandbox is included. Do not expose resume uploads to an untrusted public service without a separate document-processing threat review.
5. No third-party security audit, live dependency vulnerability scan, or production penetration test was performed for this phase.
