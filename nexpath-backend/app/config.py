from __future__ import annotations

import os


DEFAULT_DATABASE_URL = "postgresql+psycopg://nexpath:nexpath@localhost:5432/nexpath"


def database_url() -> str:
    url = (os.getenv("DATABASE_URL") or "").strip().strip('"').strip("'") or DEFAULT_DATABASE_URL
    # Hosted Postgres providers (e.g. Neon/Render) often supply postgres:// URLs.
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://") and "+" not in url.split("://", 1)[0]:
        url = "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def cors_origins() -> list[str]:
    return [origin.strip() for origin in os.getenv("CORS_ORIGINS", "").split(",") if origin.strip()]
