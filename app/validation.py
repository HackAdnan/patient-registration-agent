"""Validation and normalization of patient fields.

Pure functions with no Flask or database imports. Both the REST API and the
voice agent go through validate_patient(), so the rules live in one place.
Messages are written to make sense in a JSON response and when paraphrased aloud.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from .models import SEX_VALUES

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan",
    "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
    "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota",
    "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee",
    "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
    "AS": "American Samoa", "GU": "Guam", "MP": "Northern Mariana Islands",
    "PR": "Puerto Rico", "VI": "U.S. Virgin Islands",
}  # fmt: skip

DATE_FORMAT = "%m/%d/%Y"
EARLIEST_BIRTH_DATE = date(1900, 1, 1)
# Timezone furthest behind UTC that is used in the U.S. or its territories
# (American Samoa). "Today" is judged there, so tomorrow's date is never accepted.
_WESTERNMOST_US = timezone(timedelta(hours=-11))

_EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}")
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\ufeff\ud800-\udfff]+")


class ValidationError(Exception):
    """Carries a {field: message} mapping."""

    def __init__(self, fields: dict[str, str]):
        super().__init__("Validation failed")
        self.fields = fields


# --- Field cleaners: take a sanitized string, return the stored value or raise ValueError ---


def clean_name(value: str) -> str:
    value = value.replace("\u2019", "'").replace("\u2018", "'")
    if len(value) > 50:
        raise ValueError("must be 50 characters or fewer")
    if not all(ch.isalpha() or ch in "-'" for ch in value) or not any(map(str.isalpha, value)):
        raise ValueError("may only contain letters, hyphens and apostrophes")
    return value


def clean_date_of_birth(value: str) -> date:
    for date_format in (DATE_FORMAT, "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(value, date_format).date()
            break
        except ValueError:
            continue
    else:
        raise ValueError("must be a real calendar date in MM/DD/YYYY format")
    if parsed > datetime.now(_WESTERNMOST_US).date():
        raise ValueError("cannot be in the future")
    if parsed < EARLIEST_BIRTH_DATE:
        raise ValueError("cannot be before 1900")
    return parsed


def clean_sex(value: str) -> str:
    for option in SEX_VALUES:
        if value.lower() == option.lower():
            return option
    raise ValueError("must be one of: " + ", ".join(SEX_VALUES))


def clean_phone(value: str) -> str:
    """Accept common formatting and an optional +1, and return 10 digits."""
    if not re.fullmatch(r"[\d\s().+-]+", value):
        raise ValueError("must be a 10-digit U.S. phone number")
    digits = re.sub(r"[^0-9]", "", value)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10:
        raise ValueError(f"must be a 10-digit U.S. phone number, but {len(digits)} digits were given")
    if digits[0] in "01":
        raise ValueError("must have a valid U.S. area code, which cannot start with 0 or 1")
    return digits


def clean_email(value: str) -> str:
    local = value.split("@")[0]
    malformed_dots = ".." in value or local.startswith(".") or local.endswith(".")
    if len(value) > 254 or malformed_dots or not _EMAIL.fullmatch(value):
        raise ValueError("must be a valid email address, like name@example.com")
    return value.lower()


def clean_state(value: str) -> str:
    if value.upper() in US_STATES:
        return value.upper()
    for code, name in US_STATES.items():
        if value.lower() == name.lower():
            return code
    raise ValueError("must be a valid 2-letter U.S. state abbreviation")


def clean_zip_code(value: str) -> str:
    match = re.fullmatch(r"([0-9]{5})(?:[- ]?([0-9]{4}))?", value)
    if not match:
        raise ValueError("must be a 5-digit ZIP code or ZIP+4")
    return "-".join(filter(None, match.groups()))


def clean_member_id(value: str) -> str:
    compact = re.sub(r"[\s-]", "", value).upper()
    if not re.fullmatch(r"[A-Z0-9]{1,50}", compact):
        raise ValueError("may only contain letters and numbers")
    return compact


def text(max_length: int) -> Callable[[str], str]:
    def clean(value: str) -> str:
        if len(value) > max_length:
            raise ValueError(f"must be {max_length} characters or fewer")
        if not any(ch.isalnum() for ch in value):
            raise ValueError("must contain letters or numbers")
        return value

    return clean


@dataclass(frozen=True)
class Field:
    clean: Callable
    required: bool = False
    default: str | None = None


FIELDS: dict[str, Field] = {
    "first_name": Field(clean_name, required=True),
    "last_name": Field(clean_name, required=True),
    "date_of_birth": Field(clean_date_of_birth, required=True),
    "sex": Field(clean_sex, required=True),
    "phone_number": Field(clean_phone, required=True),
    "email": Field(clean_email),
    "address_line_1": Field(text(200), required=True),
    "address_line_2": Field(text(100)),
    "city": Field(text(100), required=True),
    "state": Field(clean_state, required=True),
    "zip_code": Field(clean_zip_code, required=True),
    "insurance_provider": Field(text(100)),
    "insurance_member_id": Field(clean_member_id),
    "preferred_language": Field(text(50), default="English"),
    "emergency_contact_name": Field(text(100)),
    "emergency_contact_phone": Field(clean_phone),
}
REQUIRED_FIELDS = [name for name, field in FIELDS.items() if field.required]
# Server-managed fields. Ignored on input so a client can GET, edit and PUT a record.
READ_ONLY_FIELDS = {"patient_id", "created_at", "updated_at", "deleted_at"}


def sanitize(value: str) -> str:
    """Drop control and invisible characters, and collapse runs of whitespace."""
    return " ".join(_CONTROL_CHARS.sub(" ", value).split())


def validate_patient(payload: dict, *, partial: bool = False) -> tuple[dict, dict[str, str]]:
    """Return (cleaned values, errors by field).

    With partial=True, missing required fields are allowed, but a required field
    that is present still may not be blank.
    """
    cleaned: dict = {}
    errors: dict[str, str] = {}

    for name in payload.keys() - FIELDS.keys() - READ_ONLY_FIELDS:
        errors[name] = "is not a recognized field"

    for name, field in FIELDS.items():
        if name not in payload:
            if not partial:
                if field.required:
                    errors[name] = "is required"
                elif field.default is not None:
                    cleaned[name] = field.default
            continue

        value = payload[name]
        if value is not None and not isinstance(value, str):
            errors[name] = "must be a string"
            continue
        value = sanitize(value or "")
        if not value:
            if field.required:
                errors[name] = "is required"
            else:
                cleaned[name] = field.default
            continue
        try:
            cleaned[name] = field.clean(value)
        except ValueError as exc:
            errors[name] = str(exc)

    return cleaned, errors
