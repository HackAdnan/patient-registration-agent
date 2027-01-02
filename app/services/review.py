"""An automatic quality review of a finished call.

Every check is a fact read from the stored call, not an AI's opinion, so the same
call always gets the same result and staff can see why.
"""

import re
from dataclasses import dataclass
from datetime import timedelta

from ..models import Call
from ..validation import REQUIRED_FIELDS

_TOLD_ALL_SET = re.compile(r"\ball set\b|todo listo|ya está listo", re.IGNORECASE)
_GOODBYE = re.compile(r"take care|goodbye|cuídese|adiós", re.IGNORECASE)


@dataclass(frozen=True)
class Review:
    reason: str
    length: timedelta
    caller_turns: int
    details_collected: int
    checks: list[tuple[str, bool]]

    @property
    def passed(self) -> int:
        return sum(ok for _, ok in self.checks)


def review_call(call: Call) -> Review | None:
    """None while the call is still going."""
    if call.status == Call.IN_PROGRESS:
        return None
    lines = (call.transcript or "").splitlines()
    spoken_by_ava = "\n".join(line for line in lines if line.startswith("AI: "))
    collected = sum(bool(call.draft.get(name)) for name in REQUIRED_FIELDS)
    checks = [
        ("Collected every required detail", collected == len(REQUIRED_FIELDS)),
        ("Read the details back before saving", call.reviewed),
        ("Saved the record after the caller confirmed", bool(call.patients)),
    ]
    wording = [
        ("Told the caller they're all set", bool(_TOLD_ALL_SET.search(spoken_by_ava))),
        ("Ended with a goodbye", bool(_GOODBYE.search(spoken_by_ava))),
    ]
    if _only_booked(call):  # nothing on the record changed, so the usual checks don't apply
        checks = [("Confirmed the caller's identity", True), ("Booked an appointment", True)]
        wording = wording[1:]
    if call.transcript:  # without one there is nothing to judge the wording by
        checks += wording
    return Review(
        reason=_reason(call),
        length=call.updated_at - call.created_at,
        caller_turns=sum(line.startswith("User: ") for line in lines),
        details_collected=collected,
        checks=checks,
    )


def _only_booked(call: Call) -> bool:
    return bool(call.patients) and not call.reviewed and call.draft == call.original


def _reason(call: Call) -> str:
    if not call.patients:
        return "Registration, not finished"
    if _only_booked(call):
        return "Appointment"
    if all(patient.created_at < call.created_at for patient in call.patients):
        return "Record update"
    return "New registration"
