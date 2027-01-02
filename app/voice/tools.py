"""The tools the LLM can call during a conversation.

Each handler takes (session, call, arguments) and returns a dict for the LLM.
The `next` text tells the model what to do with the result. Small, free models
follow an instruction attached to the latest result far more reliably than a
branch buried in a long system prompt.

Argument schemas live in voice_agent/assistant.py and must match these names.
"""

import logging
import time
from datetime import datetime

from sqlalchemy.orm import Session

from ..models import Call, Patient
from ..services import appointments, calls
from ..validation import DATE_FORMAT, FIELDS, ValidationError, clean_date_of_birth, sanitize
from .speech import build_read_back

logger = logging.getLogger(__name__)

# Models sometimes fill fields the caller never mentioned with one of these.
_PLACEHOLDERS = {"", "null", "n/a", "unknown", "undefined", "not provided"}
# Also placeholders, except in name fields: Na and None are real surnames.
_PLACEHOLDERS_UNLESS_NAME = {"na", "none"}

# With the model's own response time on top, callers get over a second of quiet
# between the goodbye and the line closing.
PAUSE_AFTER_GOODBYE = 0.7

SAVED_TOO_SOON = {
    "ok": False,
    "next": (
        "Not saved. Read the details back first, and call save_patient only after the caller "
        "has answered that they are correct."
    ),
}

REGISTER_FIRST = {
    "ok": False,
    "next": "Appointments come after registration. Say so, and finish registering them first.",
}

SAVE_FAILED = {
    "ok": False,
    "next": (
        "Nothing was saved because of a technical problem on our side. Tell the caller that "
        "plainly and apologize. Offer to try once more. If it fails again, tell them their "
        "details could not be saved, ask them to call back a little later, and end the call."
    ),
}


def record_details(session: Session, call: Call, arguments: dict) -> dict:
    details = {name: _as_text(value) for name, value in arguments.items()
               if name in FIELDS and not _is_placeholder(name, value)}
    recorded, errors = calls.record_details(call, details)
    calls.clear_optional_details(call, arguments.get("clear_fields") or [])
    missing = calls.missing_fields(call)
    result: dict = {"ok": not errors, "recorded": recorded, "still_needed": missing}

    if errors:
        result["invalid"] = errors
        result["next"] = (
            "Explain the problem briefly and ask again for only: " + ", ".join(errors) + "."
        )
        return result

    return result | (_make_offer(session, call) or {"next": _next_step(call, missing)})


def begin_update(session: Session, call: Call, arguments: dict) -> dict:
    given = sanitize(str(arguments.get("date_of_birth") or call.draft.get("date_of_birth") or ""))
    try:
        date_of_birth = clean_date_of_birth(given)
    except ValueError as exc:
        return {"ok": False, "invalid": {"date_of_birth": str(exc)},
                "next": "Ask for their date of birth again."}

    patient = calls.begin_edit(session, call, date_of_birth)
    if patient is None:
        return {
            "ok": False,
            "next": (
                "That date of birth does not match the record. Do not reveal what is on file. "
                "Check the date with the caller once; if it still does not match, offer to "
                "register them as a new patient instead."
            ),
        }
    return {
        "ok": True,
        "first_name": patient.first_name,
        "next": (
            "Identity confirmed. Ask what they would like to change, and record only that. "
            "Do not ask for details that are already on file. If they only want an "
            "appointment, go straight to find_appointment_times."
        ),
    }


def resume_previous_call(session: Session, call: Call, arguments: dict) -> dict:
    previous = calls.find_resumable_call(session, call)
    if previous is None:
        return {"ok": False, "next": "Nothing to resume. Carry on with a new registration."}
    calls.resume(call, previous)
    missing = calls.missing_fields(call)
    result = {"ok": True, "still_needed": missing}
    return result | (_make_offer(session, call) or {"next": _next_step(call, missing)})


def review_details(session: Session, call: Call, arguments: dict) -> dict:
    missing = calls.missing_fields(call)
    if missing:
        return {"ok": False, "still_needed": missing, "next": _next_step(call, missing)}
    call.reviewed = True
    return {
        "ok": True,
        "read_back": build_read_back(call.draft),
        "next": (
            "Read all of this back in natural sentences, leaving nothing out, then ask if "
            "everything is correct. Do not call save_patient until they say yes."
        ),
    }


def save_patient(session: Session, call: Call, arguments: dict) -> dict:
    if arguments.get("caller_confirmed") not in (True, "true", "True"):
        return {"ok": False, "next": "Ask the caller to confirm the details first."}
    was_edit = call.editing_patient_id is not None
    try:
        patient = calls.save_patient(session, call)
    except calls.NotReadyToSave:
        return {"ok": False, "next": "Call review_details and read everything back first."}
    except ValidationError as exc:
        return {"ok": False, "invalid": exc.fields,
                "next": "Not saved. Ask again for only: " + ", ".join(exc.fields) + "."}
    offer = (
        "Is there anything else I can help you with?"
        if was_edit
        else "Would you like to schedule your first appointment while I have you?"
    )
    return {
        "ok": True,
        "next": (
            f"{'Updated' if was_edit else 'Registered'} successfully. Say: \"You're all set, "
            f"{patient.first_name}. {offer}\" Do not end the call until they have answered. If "
            "they want an appointment, ask what day or time suits them, then call "
            "find_appointment_times. If they want to register someone else, call start_over and "
            "begin with that person's name; this record is safe."
        ),
    }


def start_over(session: Session, call: Call, arguments: dict) -> dict:
    calls.start_over(call)
    return {"ok": True, "next": "Ready for a fresh start. Begin again by asking for the name."}


def find_appointment_times(session: Session, call: Call, arguments: dict) -> dict:
    if _identified_patient(session, call) is None:
        return REGISTER_FIRST
    try:
        earliest = datetime.strptime(str(arguments.get("earliest_date") or ""), DATE_FORMAT).date()
    except ValueError:
        earliest = None  # no preference, or not a date: offer the next openings
    open_times = appointments.find_open_times(
        session, earliest=earliest, part_of_day=arguments.get("part_of_day")
    )
    if not open_times:
        return {"ok": False, "next": "Nothing is open then. Ask for another day within 60 days."}
    return {
        "ok": True,
        "open_times": [
            {"slot": slot.isoformat(timespec="minutes"), "say": appointments.describe(slot)}
            for slot in open_times
        ],
        "next": (
            "Offer one or two of these in a natural sentence, and mention it if they aren't on "
            "the day the caller asked for. When they choose, call book_appointment with its slot."
        ),
    }


def book_appointment(session: Session, call: Call, arguments: dict) -> dict:
    patient = _identified_patient(session, call)
    if patient is None:
        return REGISTER_FIRST
    try:
        slot = datetime.fromisoformat(str(arguments.get("slot")))
        appointment = appointments.book(session, patient, call, slot)
        calls.link_patient(call, patient)
    except (ValueError, appointments.SlotUnavailable):
        return {"ok": False, "next": "That time isn't open. Call find_appointment_times again."}
    return {
        "ok": True,
        "next": (
            f"Booked for {appointments.describe(appointment.starts_at)}. Confirm that day and "
            "time to the caller in one sentence, then ask if there is anything else."
        ),
    }


def say_goodbye(session: Session, call: Call, arguments: dict) -> dict:
    """Vapi speaks the goodbye before it calls this. See voice_agent/assistant.py."""
    time.sleep(PAUSE_AFTER_GOODBYE)
    return {"ok": True, "next": "The goodbye has been said. Call endCall now and say nothing more."}


HANDLERS = {
    "record_details": record_details,
    "begin_update": begin_update,
    "resume_previous_call": resume_previous_call,
    "review_details": review_details,
    "save_patient": save_patient,
    "start_over": start_over,
    "find_appointment_times": find_appointment_times,
    "book_appointment": book_appointment,
    "say_goodbye": say_goodbye,
}


def _identified_patient(session: Session, call: Call) -> Patient | None:
    """Someone this call has just saved, or who has confirmed their date of birth."""
    return session.get(Patient, call.editing_patient_id) if call.editing_patient_id else None


def _make_offer(session: Session, call: Call) -> dict | None:
    """Something to raise with the caller before carrying on. Each offer is made once."""
    if call.editing_patient_id:
        return None

    has_name = call.draft.get("first_name") and call.draft.get("last_name")
    if has_name and not call.resume_offered and calls.find_resumable_call(session, call):
        call.resume_offered = True
        return {
            "unfinished_earlier_call": True,
            "next": (
                "This caller was cut off on an earlier call. Ask if they would like to pick up "
                "where they left off. If yes, call resume_previous_call. If no, carry on."
            ),
        }

    phone_number = call.draft.get("phone_number")
    if phone_number and phone_number != call.phone_checked:
        call.phone_checked = phone_number
        existing = calls.find_existing_patient(session, call)
        if existing:
            name = f"{existing.first_name} {existing.last_name}"
            if_yes = (
                "call begin_update with the date of birth they already gave"
                if call.draft.get("date_of_birth")
                else "ask for their date of birth, wait for the answer, and then call begin_update"
            )
            return {
                "existing_patient": name,
                "next": (
                    f'Say: "It looks like we already have a record for {name}. Would you like '
                    f'to update your information instead?" If yes, {if_yes}. If no, or if '
                    "that is someone else, carry on with a new registration."
                ),
            }
    return None


def _next_step(call: Call, missing: list[str]) -> str:
    if missing:
        return "Carry on naturally. Still needed: " + ", ".join(missing) + "."
    if call.reviewed:
        return (
            "Confirm just this change with the caller, then call save_patient once they agree "
            "that everything is right."
        )
    if call.editing_patient_id:
        return "Ask if anything else needs to change. If not, call review_details."
    return (
        "All required details are in. If you have not offered the optional details yet, offer "
        "them now. Otherwise call review_details."
    )


def _is_placeholder(field: str, value) -> bool:
    if value is None:
        return True
    word = str(value).strip().lower()
    is_name = field.endswith("_name")
    return word in _PLACEHOLDERS or (word in _PLACEHOLDERS_UNLESS_NAME and not is_name)


def _as_text(value):
    """Models sometimes send a ZIP code or phone number as a JSON number."""
    return str(value) if type(value) is int else value
