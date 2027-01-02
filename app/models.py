"""Database schema.

Constraints here are the last line of defence: app/validation.py produces the
friendly error messages, and the database refuses anything that slips past it.
Regex checks use Postgres syntax, so they are only created on Postgres.
"""

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    String,
    Table,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base
from .encryption import EncryptedJSON, EncryptedText

SEX_VALUES = ("Male", "Female", "Other", "Decline to Answer")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _postgres_check(condition: str, name: str) -> CheckConstraint:
    return CheckConstraint(condition, name=name).ddl_if(dialect="postgresql")


class Patient(Base):
    __tablename__ = "patients"

    patient_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)

    first_name: Mapped[str] = mapped_column(String(50))
    last_name: Mapped[str] = mapped_column(String(50))
    date_of_birth: Mapped[date] = mapped_column(Date)
    sex: Mapped[str] = mapped_column(String(20))
    phone_number: Mapped[str] = mapped_column(String(10))  # digits only
    email: Mapped[str | None] = mapped_column(String(254))

    address_line_1: Mapped[str] = mapped_column(EncryptedText)
    address_line_2: Mapped[str | None] = mapped_column(EncryptedText)
    city: Mapped[str] = mapped_column(String(100))
    state: Mapped[str] = mapped_column(String(2))
    zip_code: Mapped[str] = mapped_column(String(10))

    insurance_provider: Mapped[str | None] = mapped_column(String(100))
    insurance_member_id: Mapped[str | None] = mapped_column(EncryptedText)
    preferred_language: Mapped[str] = mapped_column(
        String(50), default="English", server_default="English"
    )
    emergency_contact_name: Mapped[str | None] = mapped_column(String(100))
    emergency_contact_phone: Mapped[str | None] = mapped_column(String(10))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("length(first_name) >= 1", name="ck_patients_first_name"),
        CheckConstraint("length(last_name) >= 1", name="ck_patients_last_name"),
        CheckConstraint(
            "sex IN ({})".format(", ".join(f"'{value}'" for value in SEX_VALUES)),
            name="ck_patients_sex",
        ),
        CheckConstraint("length(phone_number) = 10", name="ck_patients_phone_length"),
        CheckConstraint("length(address_line_1) >= 1", name="ck_patients_address"),
        CheckConstraint("length(city) >= 1", name="ck_patients_city"),
        CheckConstraint("length(state) = 2", name="ck_patients_state_length"),
        CheckConstraint("length(zip_code) IN (5, 10)", name="ck_patients_zip_length"),
        _postgres_check("phone_number ~ '^[2-9][0-9]{9}$'", "ck_patients_phone_format"),
        _postgres_check(
            "emergency_contact_phone ~ '^[2-9][0-9]{9}$'", "ck_patients_emergency_phone_format"
        ),
        _postgres_check("state ~ '^[A-Z]{2}$'", "ck_patients_state_format"),
        _postgres_check("zip_code ~ '^[0-9]{5}(-[0-9]{4})?$'", "ck_patients_zip_format"),
        _postgres_check(
            "date_of_birth <= (created_at AT TIME ZONE 'UTC')::date",
            "ck_patients_dob_not_future",
        ),
        Index("ix_patients_phone_number", "phone_number"),
        Index("ix_patients_last_name_lower", func.lower(last_name)),
        Index("ix_patients_date_of_birth", "date_of_birth"),
    )


# A parent can register several children on one call, and a patient can call more than once.
call_patients = Table(
    "call_patients",
    Base.metadata,
    Column("call_id", ForeignKey("calls.call_id"), primary_key=True),
    Column("patient_id", ForeignKey("patients.patient_id"), primary_key=True, index=True),
)


class Call(Base):
    """One phone call: the details collected so far, and the transcript once it ends.

    Keeping the draft here rather than in the LLM's memory is what lets a caller
    resume after a dropped call.
    """

    __tablename__ = "calls"

    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    INCOMPLETE = "incomplete"

    call_id: Mapped[str] = mapped_column(String(100), primary_key=True)  # assigned by Vapi
    caller_number: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20), default=IN_PROGRESS)

    draft: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)
    # True once the agent has fetched the read-back; saving is refused before that.
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False)
    # Set while the draft edits an existing patient. `original` is that record as it
    # was loaded, so that saving writes only what the caller changed.
    editing_patient_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("patients.patient_id")
    )
    original: Mapped[dict] = mapped_column(EncryptedJSON, default=dict)

    # What the caller has already been asked, so that each offer is made once.
    resume_offered: Mapped[bool] = mapped_column(Boolean, default=False)
    phone_checked: Mapped[str | None] = mapped_column(String(10))

    # Everyone this call registered or updated.
    patients: Mapped[list[Patient]] = relationship(secondary=call_patients)

    ended_reason: Mapped[str | None] = mapped_column(String(200))
    transcript: Mapped[str | None] = mapped_column(EncryptedText)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('in_progress', 'completed', 'incomplete')", name="ck_calls_status"
        ),
        Index("ix_calls_caller_number", "caller_number"),
    )


class Appointment(Base):
    __tablename__ = "appointments"

    appointment_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    patient_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("patients.patient_id"), index=True)
    call_id: Mapped[str | None] = mapped_column(ForeignKey("calls.call_id"))
    # Clinic local time. Unique, so two callers can never be given the same slot.
    starts_at: Mapped[datetime] = mapped_column(DateTime, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
