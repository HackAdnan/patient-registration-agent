"""Patient operations shared by the REST API, the voice agent and the dashboard.

Every function takes an open session; the caller owns the transaction.
"""

import re
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..models import Patient, utcnow
from ..validation import DATE_FORMAT, FIELDS, ValidationError, validate_patient


class PatientNotFound(Exception):
    pass


def create_patient(session: Session, payload: dict) -> Patient:
    values, errors = validate_patient(payload)
    if errors:
        raise ValidationError(errors)
    patient = Patient(**values)
    session.add(patient)
    session.flush()
    return patient


def update_patient(session: Session, patient_id: uuid.UUID, payload: dict) -> Patient:
    patient = get_patient(session, patient_id)
    values, errors = validate_patient(payload, partial=True)
    if errors:
        raise ValidationError(errors)
    for name, value in values.items():
        setattr(patient, name, value)
    session.flush()
    return patient


def soft_delete_patient(session: Session, patient_id: uuid.UUID) -> Patient:
    patient = get_patient(session, patient_id)
    patient.deleted_at = utcnow()
    session.flush()
    return patient


def get_patient(session: Session, patient_id: uuid.UUID) -> Patient:
    patient = session.get(Patient, patient_id)
    if patient is None or patient.deleted_at is not None:
        raise PatientNotFound(str(patient_id))
    return patient


def list_patients(
    session: Session,
    *,
    last_name: str | None = None,
    date_of_birth: date | None = None,
    phone_number: str | None = None,
) -> list[Patient]:
    """Exact-match filters, combined with AND. Newest first."""
    query = select(Patient).where(Patient.deleted_at.is_(None))
    if last_name is not None:
        query = query.where(func.lower(Patient.last_name) == last_name.lower())
    if date_of_birth is not None:
        query = query.where(Patient.date_of_birth == date_of_birth)
    if phone_number is not None:
        query = query.where(Patient.phone_number == phone_number)
    return list(session.scalars(query.order_by(Patient.created_at.desc())))


def search_patients(session: Session, term: str) -> list[Patient]:
    """Loose search for the dashboard: part of a name, phone number or email."""
    query = select(Patient).where(Patient.deleted_at.is_(None))
    if term:
        full_name = Patient.first_name + " " + Patient.last_name
        conditions = [
            full_name.icontains(term, autoescape=True),
            Patient.email.icontains(term, autoescape=True),
        ]
        if re.fullmatch(r"[0-9\s().+-]*[0-9][0-9\s().+-]*", term):
            digits = re.sub(r"[^0-9]", "", term)[-10:]  # ignore a leading +1
            conditions.append(Patient.phone_number.contains(digits))
        query = query.where(or_(*conditions))
    return list(session.scalars(query.order_by(Patient.created_at.desc())))


def serialize_patient(patient: Patient) -> dict:
    data: dict = {"patient_id": str(patient.patient_id)}
    data.update({name: getattr(patient, name) for name in FIELDS})
    data["date_of_birth"] = format_date(patient.date_of_birth)
    for name in ("created_at", "updated_at", "deleted_at"):
        data[name] = format_timestamp(getattr(patient, name))
    return data


def format_date(value: date) -> str:
    return value.strftime(DATE_FORMAT)


def format_timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:  # SQLite returns naive datetimes; we always store UTC
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
