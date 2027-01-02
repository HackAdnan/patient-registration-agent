"""Read-only staff dashboard, rendered on the server. Jinja escapes all patient data."""

import uuid

from flask import Blueprint, abort, render_template, request

from ..database import session_scope
from ..services import appointments, calls, patients, stats
from ..services.review import review_call
from ..validation import sanitize
from .geography import STATE_CENTERS

bp = Blueprint(
    "dashboard",
    __name__,
    url_prefix="/dashboard",
    template_folder="templates",
    static_folder="static",
)


@bp.app_template_filter("phone")
def format_phone(digits: str | None) -> str:
    if not digits or len(digits) != 10:
        return digits or ""
    return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"


@bp.app_template_filter("timestamp")
def format_timestamp(value) -> str:
    return patients.format_timestamp(value) or ""


@bp.app_template_filter("date")
def format_date(value) -> str:
    return patients.format_date(value)


@bp.app_template_filter("appointment_time")
def format_appointment_time(value) -> str:
    return appointments.describe(value)


@bp.app_template_filter("duration")
def format_duration(value) -> str:
    minutes, seconds = divmod(round(value.total_seconds()), 60)
    return f"{minutes} min {seconds} sec" if minutes else f"{seconds} sec"


@bp.get("")
def patient_list():
    term = sanitize(request.args.get("q", ""))
    with session_scope() as session:
        totals = stats.get_stats(session)
        return render_template(
            "patients.html",
            patients=patients.search_patients(session, term),
            term=term,
            stats=totals,
            markers=[
                {"location": STATE_CENTERS[state], "patients": count}
                for state, count in totals.patients_by_state.items()
            ],
        )


@bp.get("/patients/<uuid:patient_id>")
def patient_detail(patient_id: uuid.UUID):
    with session_scope() as session:
        patient = patients.get_patient(session, patient_id)
        return render_template(
            "patient.html",
            patient=patient,
            appointment=appointments.next_appointment(session, patient),
            calls=calls.list_calls_for_patient(session, patient_id),
        )


@bp.get("/calls")
def call_list():
    with session_scope() as session:
        recent = calls.list_recent_calls(session)
        return render_template(
            "calls.html", calls=[(call, review_call(call)) for call in recent]
        )


@bp.get("/calls/<call_id>")
def call_detail(call_id: str):
    with session_scope() as session:
        call = calls.get_call(session, call_id)
        if call is None:
            abort(404, description="Call not found.")
        return render_template("call.html", call=call, review=review_call(call))
