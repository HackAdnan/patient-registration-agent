from sqlalchemy import text

from app.database import session_scope
from scripts.init_db import encrypt_existing_rows

from .conftest import VALID_PATIENT


def raw(app, query):
    """What is physically in the database, without the model's decryption."""
    with app.app_context(), session_scope() as session:
        return [str(value) for value in session.execute(text(query)).one()]


PATIENT = "SELECT address_line_1, insurance_member_id FROM patients"
CALL = "SELECT draft, transcript FROM calls"


def test_sensitive_values_are_encrypted_at_rest_and_readable_through_the_app(app, client, phone):
    call = phone()
    call.register(insurance_member_id="W123456789")
    call.hang_up(transcript="User: I live at 12 Oak Street")

    stored = raw(app, PATIENT) + raw(app, CALL)
    assert all("enc:v1:" in value for value in stored)
    assert "Oak" not in "".join(stored) and "W123456789" not in "".join(stored)

    [patient] = client.get("/patients").get_json()["data"]
    assert patient["address_line_1"] == "12 Oak Street"
    assert patient["insurance_member_id"] == "W123456789"
    assert "I live at 12 Oak Street" in client.get(f"/dashboard/calls/{call.id}").get_data(as_text=True)


def test_rows_from_before_encryption_still_load_and_can_be_encrypted(app, client, phone):
    key = app.config["DATA_ENCRYPTION_KEY"]
    app.config["DATA_ENCRYPTION_KEY"] = ""
    call = phone()
    call.register(insurance_member_id="ABC1")
    call.hang_up(transcript="User: Hello")
    assert raw(app, PATIENT) == ["12 Oak Street", "ABC1"]

    app.config["DATA_ENCRYPTION_KEY"] = key
    before = client.get("/patients").get_json()["data"]
    assert before[0]["address_line_1"] == VALID_PATIENT["address_line_1"]

    with app.app_context():
        assert encrypt_existing_rows() == 2
        assert encrypt_existing_rows() == 0
    assert all("enc:v1:" in value for value in raw(app, PATIENT) + raw(app, CALL))
    assert client.get("/patients").get_json()["data"] == before
