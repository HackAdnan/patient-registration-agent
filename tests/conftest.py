"""Shared fixtures. Runs on in-memory SQLite, or on Postgres if TEST_DATABASE_URL is set.

TEST_DATABASE_URL must point at a throwaway database: its tables are dropped.
"""

import json
import os
from itertools import count

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import create_app
from app.config import normalize_database_url
from app.database import Base, create_tables

SECRET = "test-secret"
ENCRYPTION_KEY = Fernet.generate_key().decode()
CALLER = "+14155550123"

VALID_PATIENT = {
    "first_name": "Maria",
    "last_name": "O'Neil-Davis",
    "date_of_birth": "03/05/1985",
    "sex": "Female",
    "phone_number": "4155550123",
    "address_line_1": "12 Oak Street",
    "city": "Austin",
    "state": "TX",
    "zip_code": "78701",
}


@pytest.fixture
def app():
    url = normalize_database_url(os.environ.get("TEST_DATABASE_URL", "sqlite://"))
    app = create_app({"TESTING": True, "DATABASE_URL": url, "VAPI_WEBHOOK_SECRET": SECRET,
                      "DATA_ENCRYPTION_KEY": ENCRYPTION_KEY, "VAPI_PUBLIC_KEY": ""})
    # Let the app's own 500 handler run instead of re-raising into the test.
    app.config["PROPAGATE_EXCEPTIONS"] = False
    if url == "sqlite://":  # one shared connection, or each would get an empty database
        engine = create_engine(url, poolclass=StaticPool,
                               connect_args={"check_same_thread": False})
        app.extensions["db_engine"] = engine
        app.extensions["db_sessionmaker"] = sessionmaker(engine, expire_on_commit=False)
    engine = app.extensions["db_engine"]
    Base.metadata.drop_all(engine)
    create_tables(app)
    yield app
    engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def break_database(app, monkeypatch):
    """Call it to make every later transaction fail on commit."""

    def activate():
        from sqlalchemy.exc import OperationalError

        real = app.extensions["db_sessionmaker"]

        def broken():
            session = real()

            def commit():
                raise OperationalError("COMMIT", {}, Exception("connection lost"))

            session.commit = commit
            return session

        monkeypatch.setitem(app.extensions, "db_sessionmaker", broken)

    return activate


class PhoneCall:
    """Drives the webhook the way Vapi does during a call."""

    _ids = count(1)

    def __init__(self, client, caller=CALLER):
        self.client = client
        self.caller = caller
        self.id = f"call-{next(self._ids)}"

    def post(self, message: dict, secret: str = SECRET):
        message = {"call": {"id": self.id}, **message}
        if self.caller:
            message["customer"] = {"number": self.caller}
        return self.client.post("/vapi/webhook", json={"message": message},
                                headers={"X-Vapi-Secret": secret})

    def tool(self, name: str, **arguments) -> dict:
        response = self.post({
            "type": "tool-calls",
            "toolCallList": [{"id": "tc-1", "type": "function",
                              "function": {"name": name, "arguments": arguments}}],
        })
        assert response.status_code == 200
        [result] = response.get_json()["results"]
        assert result["toolCallId"] == "tc-1"
        assert "\n" not in result["result"]
        return json.loads(result["result"])

    def register(self, **overrides) -> dict:
        self.tool("record_details", **{**VALID_PATIENT, **overrides})
        self.tool("review_details")
        return self.tool("save_patient", caller_confirmed=True)

    def hang_up(self, reason="customer-ended-call", transcript="AI: Hi\nUser: Hello"):
        return self.post({"type": "end-of-call-report", "endedReason": reason,
                          "artifact": {"transcript": transcript}})


@pytest.fixture
def phone(client):
    """phone() starts a new call."""
    return lambda **kwargs: PhoneCall(client, **kwargs)
