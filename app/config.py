"""Runtime configuration, read from environment variables."""

import os

DEFAULT_DATABASE_URL = "sqlite:///patients.db"


def normalize_database_url(url: str) -> str:
    """Point plain Postgres URLs (as issued by Neon) at the psycopg 3 driver."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


def load_config() -> dict:
    return {
        "DATABASE_URL": normalize_database_url(
            os.environ.get("DATABASE_URL", "").strip() or DEFAULT_DATABASE_URL
        ),
        "VAPI_WEBHOOK_SECRET": os.environ.get("VAPI_WEBHOOK_SECRET", "").strip(),
        # Encrypts transcripts and sensitive patient fields. Empty turns encryption off.
        "DATA_ENCRYPTION_KEY": os.environ.get("DATA_ENCRYPTION_KEY", "").strip(),
        # Shown on the dashboard. Ten digits, the number that reaches the voice agent.
        "PHONE_NUMBER": os.environ.get("PHONE_NUMBER", "").strip() or "7207433166",
        "LOG_LEVEL": os.environ.get("LOG_LEVEL", "INFO").strip().upper() or "INFO",
        # Largest request we expect is an end-of-call report with a full transcript.
        "MAX_CONTENT_LENGTH": 5 * 1024 * 1024,
    }
