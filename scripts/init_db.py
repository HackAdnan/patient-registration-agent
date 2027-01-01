"""Create the tables, encrypt older rows and, with --seed, add two demo patients.

Safe to run repeatedly.

    python -m scripts.init_db --seed
"""

import argparse
import uuid

from dotenv import load_dotenv
from sqlalchemy import Text, cast, select, text
from sqlalchemy.orm.attributes import flag_modified

load_dotenv()

from app import create_app  # noqa: E402  (.env must be loaded first)
from app.database import create_tables, session_scope  # noqa: E402
from app.encryption import PREFIX  # noqa: E402
from app.models import Call, Patient  # noqa: E402
from app.validation import validate_patient  # noqa: E402

# Fixed ids, so reseeding neither duplicates a record nor restores a deleted one.
SEED_PATIENTS = {
    "11111111-1111-4111-8111-111111111111": {
        "first_name": "Jane",
        "last_name": "Doe",
        "date_of_birth": "03/05/1985",
        "sex": "Female",
        "phone_number": "4155550101",
        "email": "jane.doe@example.com",
        "address_line_1": "123 Main Street",
        "address_line_2": "Apt 4B",
        "city": "San Francisco",
        "state": "CA",
        "zip_code": "94107",
        "insurance_provider": "Blue Shield",
        "insurance_member_id": "XYZ123456",
        "emergency_contact_name": "John Doe",
        "emergency_contact_phone": "4155550102",
    },
    "22222222-2222-4222-8222-222222222222": {
        "first_name": "Carlos",
        "last_name": "Rivera",
        "date_of_birth": "11/22/1970",
        "sex": "Male",
        "phone_number": "3055550143",
        "address_line_1": "88 Ocean Drive",
        "city": "Miami",
        "state": "FL",
        "zip_code": "33139-1234",
        "preferred_language": "Spanish",
    },
}


ENCRYPTED_PATIENT_FIELDS = ("address_line_1", "address_line_2", "insurance_member_id")
ENCRYPTED_CALL_FIELDS = ("draft", "original", "transcript")


def widen_encrypted_columns(app) -> None:
    """Databases created before encryption have length limits too short for ciphertext."""
    engine = app.extensions["db_engine"]
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as connection:
        for name in ENCRYPTED_PATIENT_FIELDS:
            connection.execute(text(f"ALTER TABLE patients ALTER COLUMN {name} TYPE TEXT"))


def encrypt_existing_rows() -> int:
    """Rewrite rows saved before encryption was turned on. Their timestamps are kept."""
    updated = 0
    with session_scope() as session:
        for model, marker, fields in (
            (Patient, Patient.address_line_1, ENCRYPTED_PATIENT_FIELDS),
            (Call, Call.draft, ENCRYPTED_CALL_FIELDS),
        ):
            # JSON columns hold the value in quotes, hence the leading wildcard.
            stored = cast(marker, Text)
            for row in session.scalars(select(model).where(stored.not_like(f"%{PREFIX}%"))):
                for name in (*fields, "updated_at"):
                    flag_modified(row, name)
                updated += 1
    return updated


def seed() -> int:
    added = 0
    with session_scope() as session:
        for patient_id, payload in SEED_PATIENTS.items():
            key = uuid.UUID(patient_id)
            if session.get(Patient, key) is None:
                values, errors = validate_patient(payload)
                assert not errors, errors
                session.add(Patient(patient_id=key, **values))
                added += 1
    return added


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", action="store_true", help="add demo patients")
    arguments = parser.parse_args()

    app = create_app()
    create_tables(app)
    widen_encrypted_columns(app)
    print("Tables are ready.")
    if app.config["DATA_ENCRYPTION_KEY"]:
        with app.app_context():
            print(f"Encrypted {encrypt_existing_rows()} older row(s).")
    if arguments.seed:
        with app.app_context():
            print(f"Added {seed()} demo patient(s).")


if __name__ == "__main__":
    main()
