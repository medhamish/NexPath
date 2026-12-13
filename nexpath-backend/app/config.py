from __future__ import annotations

import os


DEFAULT_DATABASE_URL = "postgresql+psycopg://nexpath:nexpath@localhost:5432/nexpath"


def database_url() -> str:
    return os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)


def cors_origins() -> list[str]:
    return [origin.strip() for origin in os.getenv("CORS_ORIGINS", "").split(",") if origin.strip()]
