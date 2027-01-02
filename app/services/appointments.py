"""First appointments. The clinic's calendar is simulated, but bookings are real rows.

Times are the clinic's local time and carry no timezone.
"""

from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Appointment, Call, Patient, utcnow

VISIT_TIMES = [time(9), time(10, 30), time(13), time(14, 30), time(16)]  # Monday to Friday
BOOKING_WINDOW = timedelta(days=60)
CLINIC_UTC_OFFSET = timedelta(hours=-7)  # Denver


class SlotUnavailable(Exception):
    pass


def clinic_today() -> date:
    return (utcnow() + CLINIC_UTC_OFFSET).date()


def find_open_times(
    session: Session, *, earliest: date | None = None, part_of_day: str | None = None, limit: int = 3
) -> list[datetime]:
    """The next open times from a date on. Never today, and never beyond the booking window."""
    tomorrow = clinic_today() + timedelta(days=1)
    day = max(earliest or tomorrow, tomorrow)
    last_day = clinic_today() + BOOKING_WINDOW
    taken = set(session.scalars(select(Appointment.starts_at)))

    found: list[datetime] = []
    while day <= last_day and len(found) < limit:
        if day.weekday() < 5:
            found += [
                slot
                for slot in (datetime.combine(day, start) for start in VISIT_TIMES)
                if slot not in taken and _matches(slot, part_of_day)
            ]
        day += timedelta(days=1)
    return found[:limit]


def book(session: Session, patient: Patient, call: Call, starts_at: datetime) -> Appointment:
    """Book a time, or move the patient's upcoming appointment to it."""
    upcoming = next_appointment(session, patient)
    if upcoming and upcoming.starts_at == starts_at:
        return upcoming
    day = starts_at.date()
    if starts_at not in find_open_times(session, earliest=day, limit=len(VISIT_TIMES)):
        raise SlotUnavailable
    appointment = upcoming or Appointment(patient_id=patient.patient_id)
    appointment.starts_at = starts_at
    appointment.call_id = call.call_id
    session.add(appointment)
    session.flush()
    return appointment


def next_appointment(session: Session, patient: Patient) -> Appointment | None:
    return session.scalars(
        select(Appointment)
        .where(
            Appointment.patient_id == patient.patient_id,
            Appointment.starts_at >= datetime.combine(clinic_today(), time()),
        )
        .order_by(Appointment.starts_at)
    ).first()


def describe(starts_at: datetime) -> str:
    """'Tuesday, January 5 at 9:00 AM'"""
    hour = starts_at.hour % 12 or 12
    return f"{starts_at:%A, %B} {starts_at.day} at {hour}:{starts_at:%M %p}"


def _matches(slot: datetime, part_of_day: str | None) -> bool:
    if part_of_day == "morning":
        return slot.hour < 12
    if part_of_day == "afternoon":
        return slot.hour >= 12
    return True
