"""Column types that encrypt sensitive values before they reach the database.

Uses Fernet: AES-128 in CBC mode, authenticated with HMAC-SHA256, so a value that
has been altered is rejected rather than decrypted to something wrong. Ciphertext
can't be searched, so fields the API filters on stay in plain columns.
"""

import json

from cryptography.fernet import Fernet
from flask import current_app
from sqlalchemy import JSON, Text
from sqlalchemy.types import TypeDecorator

# Marks encrypted values, so rows written before encryption was enabled still load.
PREFIX = "enc:v1:"


def encrypt(value: str) -> str:
    key = current_app.config["DATA_ENCRYPTION_KEY"]
    if not key:
        return value
    return PREFIX + Fernet(key).encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    if not value.startswith(PREFIX):
        return value
    return Fernet(current_app.config["DATA_ENCRYPTION_KEY"]).decrypt(
        value.removeprefix(PREFIX)
    ).decode()


class EncryptedText(TypeDecorator):
    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else encrypt(value)

    def process_result_value(self, value, dialect):
        return None if value is None else decrypt(value)


class EncryptedJSON(TypeDecorator):
    """Stored in a JSON column as a single encrypted string."""

    impl = JSON
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None or not current_app.config["DATA_ENCRYPTION_KEY"]:
            return value
        return encrypt(json.dumps(value))

    def process_result_value(self, value, dialect):
        return json.loads(decrypt(value)) if isinstance(value, str) else value
