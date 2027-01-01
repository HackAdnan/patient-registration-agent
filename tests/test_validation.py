from datetime import date, timedelta

import pytest

from app.validation import validate_patient

from .conftest import VALID_PATIENT


def errors_for(**overrides):
    return validate_patient({**VALID_PATIENT, **overrides})[1]


def cleaned(field, value):
    values, errors = validate_patient({field: value}, partial=True)
    assert errors == {}
    return values[field]


def test_valid_patient_gets_default_language():
    values, errors = validate_patient(VALID_PATIENT)
    assert errors == {}
    assert values["preferred_language"] == "English"
    assert values["date_of_birth"] == date(1985, 3, 5)


@pytest.mark.parametrize("field, value", [
    ("first_name", "J4ne"),
    ("first_name", "-"),
    ("first_name", "a" * 51),
    ("last_name", "Doe; DROP TABLE"),
    ("date_of_birth", (date.today() + timedelta(days=2)).strftime("%m/%d/%Y")),
    ("date_of_birth", "02/30/1990"),
    ("date_of_birth", "13/01/1990"),
    ("date_of_birth", "03/05/85"),
    ("date_of_birth", "01/01/1899"),
    ("sex", "F"),
    ("phone_number", "555"),
    ("phone_number", "1234567890"),
    ("phone_number", "415555012x"),
    ("phone_number", "٤١٥٥٥٥٠١٢٣"),
    ("email", "jane@"),
    ("email", "jane..doe@example.com"),
    ("address_line_1", "..."),
    ("city", "x" * 101),
    ("state", "ZZ"),
    ("zip_code", "1234"),
    ("zip_code", "94107-12"),
    ("insurance_member_id", "AB#12"),
    ("emergency_contact_phone", "911"),
])
def test_invalid_values_are_reported_against_their_field(field, value):
    assert list(errors_for(**{field: value})) == [field]


@pytest.mark.parametrize("field, value, expected", [
    ("first_name", "  José ", "José"),
    ("last_name", "O\u2019Brien", "O'Brien"),
    ("date_of_birth", "1985-03-05", date(1985, 3, 5)),
    ("sex", "decline to answer", "Decline to Answer"),
    ("phone_number", "+1 (415) 555-0123", "4155550123"),
    ("email", "Jane.Doe@Example.COM", "jane.doe@example.com"),
    ("address_line_1", "12\x00 Oak\n  Street", "12 Oak Street"),
    ("address_line_1", "12 Oak \ud800", "12 Oak"),
    ("state", "california", "CA"),
    ("zip_code", "941071234", "94107-1234"),
    ("insurance_member_id", "abc 123-456", "ABC123456"),
    ("email", "", None),
    ("preferred_language", None, "English"),
])
def test_values_are_normalized(field, value, expected):
    assert cleaned(field, value) == expected


def test_all_missing_required_fields_are_reported_together():
    _, errors = validate_patient({"first_name": "Jane"})
    assert set(errors) == set(VALID_PATIENT) - {"first_name"}


def test_partial_allows_missing_but_not_blank_required_fields():
    assert validate_patient({"city": "Austin"}, partial=True) == ({"city": "Austin"}, {})
    assert validate_patient({"city": " "}, partial=True)[1] == {"city": "is required"}


def test_unknown_and_non_string_fields_are_rejected():
    assert set(errors_for(nickname="Jay", zip_code=78701)) == {"nickname", "zip_code"}
