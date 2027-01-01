"""REST endpoints for /patients. HTTP concerns only; logic is in services/patients.py."""

import uuid

from flask import Blueprint, abort, request

from ..database import session_scope
from ..services import patients as service
from ..validation import clean_date_of_birth, clean_phone, sanitize
from .responses import success

bp = Blueprint("patients", __name__, url_prefix="/patients")

FILTERS = {
    "last_name": str,
    "date_of_birth": clean_date_of_birth,
    "phone_number": clean_phone,
}


@bp.get("")
def list_patients():
    filters = _read_filters()
    with session_scope() as session:
        found = service.list_patients(session, **filters)
        return success([service.serialize_patient(patient) for patient in found])


@bp.get("/<patient_id>")
def get_patient(patient_id: str):
    with session_scope() as session:
        patient = service.get_patient(session, _parse_id(patient_id))
        return success(service.serialize_patient(patient))


@bp.post("")
def create_patient():
    payload = _read_json_object()
    with session_scope() as session:
        patient = service.create_patient(session, payload)
        data = service.serialize_patient(patient)
    # Respond only after the transaction has committed.
    return success(data, 201)


@bp.put("/<patient_id>")
def update_patient(patient_id: str):
    payload = _read_json_object()
    with session_scope() as session:
        patient = service.update_patient(session, _parse_id(patient_id), payload)
        data = service.serialize_patient(patient)
    return success(data)


@bp.delete("/<patient_id>")
def delete_patient(patient_id: str):
    with session_scope() as session:
        patient = service.soft_delete_patient(session, _parse_id(patient_id))
        data = service.serialize_patient(patient)
    return success(data)


def _parse_id(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        abort(400, description="patient_id must be a valid UUID.")


def _read_json_object() -> dict:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        abort(400, description="Request body must be a JSON object.")
    if not payload:
        abort(400, description="Request body is empty.")
    return payload


def _read_filters() -> dict:
    """Blank filters are ignored; malformed ones are a 400 rather than an empty list."""
    filters = {}
    for name, parse in FILTERS.items():
        # An unescaped + in a query string arrives as a space; sanitize() trims it.
        value = sanitize(request.args.get(name, ""))
        if not value:
            continue
        try:
            filters[name] = parse(value)
        except ValueError as exc:
            abort(400, description=f"Query parameter {name} {exc}.")
    return filters
