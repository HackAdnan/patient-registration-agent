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
        # A Vapi *public* key turns on the dashboard's "Talk to Ava" button. It is sent to
        # browsers by design, so restrict it in Vapi to this site and this assistant.
        "VAPI_PUBLIC_KEY": os.environ.get("VAPI_PUBLIC_KEY", "").strip(),
        "VAPI_ASSISTANT_ID": os.environ.get("VAPI_ASSISTANT_ID", "").strip()
        or "8c13d467-56fc-4ce1-aad6-7f85a5447d3c",
        "LOG_LEVEL": os.environ.get("LOG_LEVEL", "INFO").strip().upper() or "INFO",
        # Largest request we expect is an end-of-call report with a full transcript.
        "MAX_CONTENT_LENGTH": 5 * 1024 * 1024,
    }
