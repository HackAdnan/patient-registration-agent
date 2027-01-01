import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.database import session_scope

from .conftest import VALID_PATIENT


def create(client, **overrides):
    response = client.post("/patients", json={**VALID_PATIENT, **overrides})
    assert response.status_code == 201, response.get_json()
    return response.get_json()["data"]


def test_create_returns_the_record_in_the_envelope(client):
    response = client.post("/patients", json=VALID_PATIENT)
    body = response.get_json()
    assert response.status_code == 201
    assert body["error"] is None
    assert uuid.UUID(body["data"]["patient_id"])
    assert body["data"]["created_at"].endswith("Z")
    assert {name: body["data"][name] for name in VALID_PATIENT} == VALID_PATIENT


def test_created_patient_can_be_fetched(client):
    patient = create(client)
    response = client.get(f"/patients/{patient['patient_id']}")
    assert response.status_code == 200
    assert response.get_json() == {"data": patient, "error": None}


def test_invalid_fields_return_422_with_details(client):
    response = client.post("/patients", json={**VALID_PATIENT, "phone_number": "555"})
    body = response.get_json()
    assert response.status_code == 422
    assert body["data"] is None
    assert list(body["error"]["fields"]) == ["phone_number"]
    assert client.get("/patients").get_json()["data"] == []


@pytest.mark.parametrize("body", ["{not json", "[]", "{}", ""])
def test_malformed_body_returns_400(client, body):
    response = client.post("/patients", data=body, content_type="application/json")
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "bad_request"


def test_filters(client):
    maria = create(client)
    jane = create(client, first_name="Jane", last_name="Doe", phone_number="2125550199",
                  date_of_birth="01/02/1990")

    def ids(**query):
        response = client.get("/patients", query_string=query)
        assert response.status_code == 200
        return [patient["patient_id"] for patient in response.get_json()["data"]]

    assert ids() == [jane["patient_id"], maria["patient_id"]]  # newest first
    assert ids(last_name="doe") == [jane["patient_id"]]
    assert ids(date_of_birth="03/05/1985") == [maria["patient_id"]]
    assert ids(date_of_birth="1985-03-05") == [maria["patient_id"]]
    assert ids(phone_number="(212) 555-0199") == [jane["patient_id"]]
    assert ids(last_name="doe", phone_number="4155550123") == []
    assert client.get("/patients?phone_number=+12125550199").get_json()["data"] == [jane]


def test_malformed_filter_returns_400(client):
    assert client.get("/patients?date_of_birth=yesterday").status_code == 400
    assert client.get("/patients?phone_number=12").status_code == 400


def test_partial_update_changes_only_given_fields(client):
    patient = create(client, email="old@example.com")
    response = client.put(f"/patients/{patient['patient_id']}", json={"city": "Dallas"})
    updated = response.get_json()["data"]
    assert response.status_code == 200
    assert updated["city"] == "Dallas"
    assert updated["updated_at"] >= patient["updated_at"]
    unchanged = {"city", "updated_at"}
    assert {k: v for k, v in updated.items() if k not in unchanged} == {
        k: v for k, v in patient.items() if k not in unchanged
    }


def test_a_fetched_record_can_be_put_back(client):
    patient = create(client)
    response = client.put(f"/patients/{patient['patient_id']}", json=patient)
    assert response.status_code == 200
    assert response.get_json()["data"]["patient_id"] == patient["patient_id"]


def test_invalid_update_returns_422_and_changes_nothing(client):
    patient = create(client)
    url = f"/patients/{patient['patient_id']}"
    response = client.put(url, json={"city": "Dallas", "state": "ZZ", "last_name": None})
    assert response.status_code == 422
    assert set(response.get_json()["error"]["fields"]) == {"state", "last_name"}
    assert client.get(url).get_json()["data"] == patient


def test_delete_is_soft(client, app):
    patient = create(client)
    url = f"/patients/{patient['patient_id']}"
    response = client.delete(url)
    assert response.status_code == 200
    assert response.get_json()["data"]["deleted_at"]

    assert client.get(url).status_code == 404
    assert client.put(url, json={"city": "Dallas"}).status_code == 404
    assert client.delete(url).status_code == 404
    assert client.get("/patients").get_json()["data"] == []
    with app.app_context(), session_scope() as session:
        assert session.scalar(text("SELECT count(*) FROM patients")) == 1


def test_unknown_and_malformed_ids(client):
    assert client.get(f"/patients/{uuid.uuid4()}").status_code == 404
    assert client.get("/patients/123").status_code == 400


def test_unknown_routes_and_methods_use_the_envelope(client):
    assert client.get("/nope").get_json()["error"]["code"] == "not_found"
    assert client.patch("/patients").status_code == 405


def test_database_failure_returns_500_without_leaking_details(client, break_database):
    break_database()
    response = client.post("/patients", json=VALID_PATIENT)
    assert response.status_code == 500
    assert response.get_json()["data"] is None
    assert "connection lost" not in response.get_data(as_text=True)


def test_database_rejects_bad_rows_that_bypass_validation(client, app):
    create(client)
    with app.app_context(), pytest.raises(IntegrityError), session_scope() as session:
        session.execute(text("UPDATE patients SET sex = 'F'"))


def test_health(client):
    assert client.get("/health").get_json() == {"data": {"status": "ok"}, "error": None}
