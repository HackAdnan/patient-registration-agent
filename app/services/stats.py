"""Headline numbers for the dashboard."""

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Appointment, Call, Patient


@dataclass(frozen=True)
class Stats:
    patients_by_state: dict[str, int]
    calls: int
    registered_by_phone: int
    appointments: int

    @property
    def patients(self) -> int:
        return sum(self.patients_by_state.values())


def get_stats(session: Session) -> Stats:
    by_state = session.execute(
        select(Patient.state, func.count()).where(Patient.deleted_at.is_(None)).group_by(Patient.state)
    )
    registered_by_phone = (
        select(func.count(func.distinct(Patient.patient_id)))
        .join(Call.patients)
        .where(Patient.deleted_at.is_(None))
    )
    appointments = (
        select(func.count())
        .select_from(Appointment)
        .join(Patient)
        .where(Patient.deleted_at.is_(None))
    )
    return Stats(
        patients_by_state={state: count for state, count in by_state},
        calls=session.scalar(select(func.count()).select_from(Call)),
        registered_by_phone=session.scalar(registered_by_phone),
        appointments=session.scalar(appointments),
    )
