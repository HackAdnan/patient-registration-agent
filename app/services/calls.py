"""State of an in-progress phone registration, stored per call.

The LLM holds the conversation; this module holds the facts. Every detail is
validated and stored as the caller gives it, so the read-back and the final save
use stored values rather than the model's recollection of them.
"""

import uuid
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import Call, Patient, utcnow
from ..validation import FIELDS, REQUIRED_FIELDS, ValidationError, validate_patient
from . import patients

RESUME_WINDOW = timedelta(hours=24)
# The phone number comes right after the name, so returning patients are
# recognized before they have answered everything again.
_ASK_FIRST = ["first_name", "last_name", "phone_number"]
ASKING_ORDER = _ASK_FIRST + [name for name in REQUIRED_FIELDS if name not in _ASK_FIRST]


class NotReadyToSave(Exception):
    """The details have not been read back to the caller yet."""


def get_or_create_call(session: Session, call_id: str, caller_number: str | None = None) -> Call:
    call = session.get(Call, call_id, with_for_update=True)
    if call is None:
        try:
            with session.begin_nested():
                call = Call(call_id=call_id, caller_number=caller_number, draft={}, original={})
                session.add(call)
        except IntegrityError:  # another webhook for this call got there first
            call = session.get(Call, call_id, with_for_update=True)
    if caller_number and not call.caller_number:
        call.caller_number = caller_number
    return call


def record_details(call: Call, details: dict) -> tuple[dict, dict[str, str]]:
    """Validate details and merge the good ones into the draft.

    Valid fields are kept even when others fail, so the agent only has to
    re-ask for the ones that were wrong. Returns (recorded, errors).
    """
    cleaned, errors = validate_patient(details, partial=True)
    recorded = _to_draft(cleaned)
    call.draft = {**call.draft, **recorded}
    if errors:
        # The caller just replaced a value we couldn't accept, so the stored one is wrong.
        call.reviewed = False
    if _is_different_person(call):
        _start_draft_for_different_person(call)
    return recorded, errors


def clear_optional_details(call: Call, names: list[str]) -> None:
    """Blank optional fields. They stay in the draft as None so an edit clears them too."""
    clearable = {name: FIELDS[name].default for name in names
                 if name in FIELDS and not FIELDS[name].required}
    call.draft = {**call.draft, **clearable}


def missing_fields(call: Call) -> list[str]:
    return [name for name in ASKING_ORDER if not call.draft.get(name)]


def start_over(call: Call) -> None:
    """Clear the draft. Patients already saved on this call are not affected."""
    call.draft = {}
    call.original = {}
    call.reviewed = False
    call.editing_patient_id = None
    call.phone_checked = None
    call.status = Call.IN_PROGRESS


def find_existing_patient(session: Session, call: Call) -> Patient | None:
    """A patient already registered under the phone number in the draft.

    Families share numbers, so prefer the one whose name matches the caller.
    """
    phone_number = call.draft.get("phone_number")
    if not phone_number:
        return None
    matches = patients.list_patients(session, phone_number=phone_number)
    for patient in matches:
        if _same_name(call.draft, patient.first_name, patient.last_name):
            return patient
    return matches[0] if matches else None


def begin_edit(session: Session, call: Call, date_of_birth: date) -> Patient | None:
    """Switch the call to editing an existing patient, if phone and birth date both match."""
    phone_number = call.draft.get("phone_number")
    if not phone_number:
        return None
    matches = patients.list_patients(
        session, phone_number=phone_number, date_of_birth=date_of_birth
    )
    if not matches:
        return None
    # Twins share a phone number and a birthday, so use the name to choose.
    patient = next(
        (p for p in matches if _same_name(call.draft, p.first_name, p.last_name)), matches[0]
    )
    stored = _to_draft({name: getattr(patient, name) for name in FIELDS})
    # Keep what was said on this call, except what identified the caller: the stored
    # spelling and birth date are more trustworthy than a first transcription.
    # The caller can still change them from here.
    identity = ("first_name", "last_name", "date_of_birth")
    said_now = {name: value for name, value in call.draft.items() if name not in identity}
    call.draft = {**stored, **said_now}
    call.original = stored
    call.editing_patient_id = patient.patient_id
    call.reviewed = False
    return patient


def find_resumable_call(session: Session, call: Call) -> Call | None:
    """A recent unfinished registration from the same number, under the same name.

    Dropped edits are not offered: their drafts hold an existing patient's details,
    which are only released after a birth date check.
    """
    if not call.caller_number:
        return None
    query = (
        select(Call)
        .where(
            Call.caller_number == call.caller_number,
            Call.call_id != call.call_id,
            Call.updated_at >= utcnow() - RESUME_WINDOW,
        )
        .order_by(Call.created_at.desc())
        .limit(10)
    )
    for previous in session.scalars(query):
        if any(_same_name(call.draft, p.first_name, p.last_name) for p in previous.patients):
            return None  # they have finished since; anything older is out of date
        if previous.status == Call.COMPLETED or previous.editing_patient_id:
            continue
        # A bare name is not worth offering to resume.
        has_progress = len([value for value in previous.draft.values() if value]) > 2
        if has_progress and _same_name(
            call.draft, previous.draft.get("first_name"), previous.draft.get("last_name")
        ):
            return previous
    return None


def resume(call: Call, previous: Call) -> None:
    call.draft = {**previous.draft, **call.draft}
    call.reviewed = False


def save_patient(session: Session, call: Call) -> Patient:
    """Create or update the patient from the draft."""
    missing = missing_fields(call)
    if missing:
        raise ValidationError({name: "is required" for name in missing})
    if not call.reviewed:
        raise NotReadyToSave

    target_id = call.editing_patient_id or _find_same_person(session, call)
    # Write only what the caller changed, so an edit made elsewhere since the record
    # was loaded is not undone. For a new registration, original is empty.
    changes = {name: value for name, value in call.draft.items()
               if name not in call.original or call.original[name] != value}
    try:
        if target_id is None:
            raise patients.PatientNotFound
        patient = patients.update_patient(session, target_id, changes)
    except patients.PatientNotFound:  # new, or deleted by staff during the call
        patient = patients.create_patient(session, call.draft)

    link_patient(call, patient)
    # A repeated save, or a late correction, now edits this record instead of adding another.
    call.editing_patient_id = patient.patient_id
    call.original = dict(call.draft)
    session.flush()
    return patient


def link_patient(call: Call, patient: Patient) -> None:
    """Record that this call achieved something for this patient."""
    if patient not in call.patients:
        call.patients.append(patient)
    call.status = Call.COMPLETED


def finish_call(
    session: Session,
    call_id: str,
    *,
    caller_number: str | None,
    ended_reason: str | None,
    transcript: str | None,
) -> Call:
    """Store the end-of-call report. Safe to receive more than once."""
    call = get_or_create_call(session, call_id, caller_number)
    call.ended_reason = ended_reason
    call.transcript = transcript
    if call.status != Call.COMPLETED:
        call.status = Call.INCOMPLETE
    return call


def get_call(session: Session, call_id: str) -> Call | None:
    return session.get(Call, call_id)


def list_recent_calls(session: Session, limit: int = 50) -> list[Call]:
    return list(session.scalars(select(Call).order_by(Call.created_at.desc()).limit(limit)))


def list_calls_for_patient(session: Session, patient_id: uuid.UUID) -> list[Call]:
    query = select(Call).where(Call.patients.any(Patient.patient_id == patient_id))
    return list(session.scalars(query.order_by(Call.created_at.desc())))


def _is_different_person(call: Call) -> bool:
    """A new first name and a new birth date mean someone else, not a correction."""
    return bool(call.editing_patient_id) and all(
        call.draft[name] != call.original[name] for name in ("first_name", "date_of_birth")
    )


def _start_draft_for_different_person(call: Call) -> None:
    """Carry over only what was said since the last person's record was loaded or saved."""
    said_since = {name: value for name, value in call.draft.items()
                  if value != call.original.get(name)}
    start_over(call)
    call.draft = said_since


def _find_same_person(session: Session, call: Call) -> uuid.UUID | None:
    """Same name, birth date and phone number: update that record, never duplicate it."""
    cleaned, _ = validate_patient(call.draft, partial=True)
    for patient in patients.list_patients(
        session,
        phone_number=cleaned["phone_number"],
        date_of_birth=cleaned["date_of_birth"],
    ):
        if _same_name(call.draft, patient.first_name, patient.last_name):
            return patient.patient_id
    return None


def _same_name(draft: dict, first_name: str | None, last_name: str | None) -> bool:
    def key(first: str | None, last: str | None) -> tuple[str, str]:
        return (first or "").casefold(), (last or "").casefold()

    return key(draft.get("first_name"), draft.get("last_name")) == key(first_name, last_name)


def _to_draft(values: dict) -> dict:
    """Drafts are stored as JSON, so dates become MM/DD/YYYY strings."""
    return {
        name: patients.format_date(value) if isinstance(value, date) else value
        for name, value in values.items()
    }
