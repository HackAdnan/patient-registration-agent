"""Create the tables and, with --seed, two demo patients. Safe to run repeatedly.

    python -m scripts.init_db --seed
"""

import argparse
import uuid

from dotenv import load_dotenv

load_dotenv()

from app import create_app  # noqa: E402  (.env must be loaded first)
from app.database import create_tables, session_scope  # noqa: E402
from app.models import Patient  # noqa: E402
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
    print("Tables are ready.")
    if arguments.seed:
        with app.app_context():
            print(f"Added {seed()} demo patient(s).")


if __name__ == "__main__":
    main()
