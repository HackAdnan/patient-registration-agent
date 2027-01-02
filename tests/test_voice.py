import json
import logging
import re

from .conftest import VALID_PATIENT


def all_patients(client):
    return client.get("/patients").get_json()["data"]


def test_requests_without_the_secret_are_rejected(app, phone):
    message = {"type": "tool-calls", "toolCallList": []}
    assert phone().post(message, secret="wrong").status_code == 401
    app.config["VAPI_WEBHOOK_SECRET"] = ""
    assert phone().post(message, secret="").status_code == 401


def test_full_registration(client, phone):
    call = phone()
    result = call.tool("record_details", first_name="Maria", last_name="Davies")
    assert result["ok"] and "phone_number" in result["still_needed"]

    call.tool("record_details", last_name="Davis")  # a correction
    rest = {k: v for k, v in VALID_PATIENT.items() if k not in ("first_name", "last_name")}
    assert call.tool("record_details", **rest)["still_needed"] == []

    read_back = call.tool("review_details")["read_back"]
    assert "Maria Davis, last name spelled D as in David, A, V as in Victor, I, S." in read_back
    assert "March 5, 1985" in read_back
    assert "4 1 5, 5 5 5, 0 1 2 3" in read_back
    assert "Austin, Texas, 7 8 7 0 1" in read_back
    assert all_patients(client) == []  # nothing is saved before confirmation

    assert "You're all set, Maria" in call.tool("save_patient", caller_confirmed=True)["next"]
    [patient] = all_patients(client)
    assert patient["last_name"] == "Davis"


def test_arguments_may_arrive_as_a_json_string(phone):
    response = phone().post({"type": "tool-calls", "toolCallList": [
        {"id": "a", "function": {"name": "record_details", "arguments": '{"first_name": "Ana"}'}}
    ]})
    result = json.loads(response.get_json()["results"][0]["result"])
    assert result["recorded"] == {"first_name": "Ana"}


def test_invalid_field_is_re_asked_and_valid_ones_are_kept(phone):
    call = phone()
    result = call.tool("record_details", date_of_birth="03/05/2085", phone_number="555", sex="Male")
    assert set(result["invalid"]) == {"date_of_birth", "phone_number"}
    assert "future" in result["invalid"]["date_of_birth"]
    assert "3 digits" in result["invalid"]["phone_number"]
    assert "sex" not in result["still_needed"]


def test_placeholder_values_do_not_overwrite_real_ones(phone):
    call = phone()
    call.tool("record_details", first_name="Maria", email="maria@example.com")
    result = call.tool("record_details", first_name="", email="null", city="unknown", sex="Other")
    assert result["ok"] and result["recorded"] == {"sex": "Other"}


def test_saving_requires_all_fields_a_read_back_and_confirmation(client, phone):
    call = phone()
    call.tool("record_details", first_name="Maria")
    assert not call.tool("review_details")["ok"]
    assert not call.tool("save_patient", caller_confirmed=True)["ok"]

    call.tool("record_details", **VALID_PATIENT)
    assert not call.tool("save_patient", caller_confirmed=True)["ok"]  # not read back yet
    call.tool("review_details")
    assert not call.tool("save_patient", caller_confirmed=False)["ok"]
    assert all_patients(client) == []
    assert call.tool("save_patient", caller_confirmed=True)["ok"]


def test_saving_twice_or_correcting_after_saving_keeps_one_record(client, phone):
    call = phone()
    call.register()
    call.tool("save_patient", caller_confirmed=True)
    call.tool("record_details", zip_code="78702")
    call.tool("save_patient", caller_confirmed=True)
    [patient] = all_patients(client)
    assert patient["zip_code"] == "78702"


def test_start_over_clears_everything(client, phone):
    call = phone()
    call.tool("record_details", **VALID_PATIENT)
    call.tool("review_details")
    call.tool("start_over")
    result = call.tool("record_details", first_name="Ana")
    assert "last_name" in result["still_needed"]
    assert not call.tool("save_patient", caller_confirmed=True)["ok"]


def test_two_people_can_be_registered_on_one_call(client, phone):
    call = phone()
    call.register()
    call.tool("start_over")
    call.register(first_name="Leo", date_of_birth="06/01/2015")
    assert {p["first_name"] for p in all_patients(client)} == {"Maria", "Leo"}


def test_optional_details_can_be_withdrawn(client, phone):
    call = phone()
    call.tool("record_details", email="maria@example.com")
    call.tool("record_details", clear_fields=["email", "first_name"])
    call.register()
    [patient] = all_patients(client)
    assert patient["email"] is None and patient["first_name"] == "Maria"


def test_returning_caller_is_recognized_and_updated(client, phone):
    phone().register(email="maria@example.com")

    call = phone()
    call.tool("record_details", first_name="Maria", last_name="O'Neil-Davis")
    result = call.tool("record_details", phone_number="4155550123")
    assert result["existing_patient"] == "Maria O'Neil-Davis"

    refused = call.tool("begin_update", date_of_birth="01/01/1990")
    assert not refused["ok"] and "1985" not in json.dumps(refused)

    assert call.tool("begin_update", date_of_birth="03/05/1985")["ok"]
    call.tool("record_details", address_line_1="99 New Road")
    assert "99 New Road" in call.tool("review_details")["read_back"]
    assert call.tool("save_patient", caller_confirmed=True)["ok"]

    [patient] = all_patients(client)
    assert patient["address_line_1"] == "99 New Road"
    assert patient["email"] == "maria@example.com"


def test_family_member_on_the_same_number_gets_their_own_record(client, phone):
    phone().register()
    call = phone()
    result = call.tool("record_details", first_name="Leo", last_name="Davis",
                       phone_number="4155550123")
    assert result["existing_patient"] == "Maria O'Neil-Davis"
    call.register(first_name="Leo", last_name="Davis", date_of_birth="06/01/2015")
    assert len(all_patients(client)) == 2


def test_same_person_registering_again_is_not_duplicated(client, phone):
    phone().register(email="maria@example.com")
    phone().register(city="Dallas")
    [patient] = all_patients(client)
    assert patient["city"] == "Dallas" and patient["email"] == "maria@example.com"


def test_dropped_call_can_be_resumed(client, phone):
    first = phone()
    first.tool("record_details", first_name="Maria", last_name="Davis", sex="Female",
               phone_number="4155550123")
    first.hang_up()

    second = phone()
    assert "unfinished_earlier_call" not in second.tool("record_details", first_name="Maria")
    assert second.tool("record_details", last_name="davis")["unfinished_earlier_call"]
    still_needed = second.tool("resume_previous_call")["still_needed"]
    assert "sex" not in still_needed and "city" in still_needed


def test_resume_is_only_offered_to_the_same_person_and_number(phone):
    first = phone()
    first.tool("record_details", first_name="Maria", last_name="Davis", sex="Female",
               phone_number="4155550123")
    first.hang_up()
    name = {"first_name": "Maria", "last_name": "Davis"}
    assert "unfinished_earlier_call" not in phone(caller="+12125550100").tool("record_details", **name)
    assert "unfinished_earlier_call" not in phone(caller=None).tool("record_details", **name)
    assert "unfinished_earlier_call" not in phone().tool(
        "record_details", first_name="Leo", last_name="Davis")


def test_failed_save_is_reported_and_can_be_retried(app, client, phone, break_database):
    call = phone()
    call.tool("record_details", **VALID_PATIENT)
    call.tool("review_details")
    working = app.extensions["db_sessionmaker"]
    break_database()
    result = call.tool("save_patient", caller_confirmed=True)
    assert result["ok"] is False and "Nothing was saved" in result["next"]
    app.extensions["db_sessionmaker"] = working
    assert all_patients(client) == []
    assert call.tool("save_patient", caller_confirmed=True)["ok"]
    assert len(all_patients(client)) == 1


def test_unknown_tool_returns_a_speakable_error(phone):
    assert phone().tool("launch_rocket")["ok"] is False


def test_collected_data_and_transcript_are_logged(phone, caplog):
    caplog.set_level(logging.INFO)
    call = phone()
    call.register()
    call.hang_up(transcript="AI: Hi\nUser: I am Maria")
    assert "patient_saved" in caplog.text and "78701" in caplog.text
    assert "I am Maria" in caplog.text


def test_dashboard_shows_patients_calls_and_transcripts(client, phone):
    call = phone()
    call.post({"type": "status-update", "status": "in-progress"})
    assert "In progress" in client.get("/dashboard/calls").get_data(as_text=True)
    call.register(city="<script>alert(1)</script>")
    call.hang_up(transcript="AI: Hello there\nUser: Hi Ava")
    call.hang_up(transcript="AI: Hello there\nUser: Hi Ava")  # Vapi may deliver twice

    [patient] = all_patients(client)
    listing = client.get("/dashboard?q=maria").get_data(as_text=True)
    assert "O&#39;Neil-Davis" in listing and "<script>alert" not in listing
    assert "No patients match" in client.get("/dashboard?q=zzz").get_data(as_text=True)
    detail = client.get(f"/dashboard/patients/{patient['patient_id']}").get_data(as_text=True)
    assert "Hi Ava" in detail
    assert "Completed" in client.get(f"/dashboard/calls/{call.id}").get_data(as_text=True)


def test_dashboard_numbers_and_globe_reflect_the_data(client, phone):
    call = phone()
    call.register()
    call.tool("start_over")
    call.register(first_name="Leo", date_of_birth="06/01/2015", state="NY")
    phone().post({"type": "status-update", "status": "in-progress"})
    client.post("/patients", json={**VALID_PATIENT, "first_name": "Ana"})

    page = client.get("/dashboard").get_data(as_text=True)
    numbers = [int(n) for n in re.findall(r"<dd data-count>(\d+)</dd>", page)]
    assert numbers == [3, 2, 2, 0]  # patients, by phone, calls, appointments
    markers = json.loads(re.search(r"data-markers='(.*?)'", page).group(1))
    assert sorted(marker["patients"] for marker in markers) == [1, 2]
    assert "data-markers" not in client.get("/dashboard?q=leo").get_data(as_text=True)


def test_browser_call_button_appears_only_with_a_public_key(app, client):
    assert "Talk to Ava" not in client.get("/dashboard").get_data(as_text=True)
    app.config["VAPI_PUBLIC_KEY"] = "public-key"
    page = client.get("/dashboard").get_data(as_text=True)
    assert "Talk to Ava" in page and 'data-public-key="public-key"' in page
    assert "Talk to Ava" not in client.get("/dashboard?q=jane").get_data(as_text=True)


# --- Regressions found in review ---


def test_second_person_without_start_over_does_not_overwrite_the_first(client, phone):
    call = phone()
    call.register(email="maria@example.com")
    call.tool("record_details", first_name="Leo")
    result = call.tool("record_details", date_of_birth="06/01/2015", sex="Male")
    assert "phone_number" in result["still_needed"]
    call.register(first_name="Leo", last_name="Davis", date_of_birth="06/01/2015", sex="Male")
    emails = {p["first_name"]: p["email"] for p in all_patients(client)}
    assert emails == {"Maria": "maria@example.com", "Leo": None}


def test_begin_update_keeps_the_stored_birth_date(client, phone):
    phone().register()
    call = phone()
    call.tool("record_details", phone_number="4155550123", date_of_birth="03/05/1986")
    assert not call.tool("begin_update", date_of_birth="03/05/1986")["ok"]
    assert call.tool("begin_update", date_of_birth="03/05/1985")["ok"]
    call.tool("review_details")
    assert call.tool("save_patient", caller_confirmed=True)["ok"]
    assert all_patients(client)[0]["date_of_birth"] == "03/05/1985"


def test_a_dropped_update_cannot_be_resumed_without_the_birth_date(phone):
    phone().register()
    name = {"first_name": "Maria", "last_name": "O'Neil-Davis"}
    dropped = phone()
    dropped.tool("record_details", phone_number="4155550123")
    dropped.tool("begin_update", date_of_birth="03/05/1985")
    dropped.hang_up()
    call = phone()
    assert "unfinished_earlier_call" not in call.tool("record_details", **name)
    assert not call.tool("resume_previous_call")["ok"]


def test_a_draft_is_not_offered_once_the_caller_has_finished(phone):
    details = {**VALID_PATIENT, "address_line_1": "1 Wrong St"}
    details.pop("zip_code")
    first = phone()
    first.tool("record_details", **details)
    first.hang_up()
    phone().register()
    result = phone().tool("record_details", first_name="Maria", last_name="O'Neil-Davis")
    assert "unfinished_earlier_call" not in result


def test_review_and_save_in_one_message_does_not_save(client, phone):
    call = phone()
    call.tool("record_details", **VALID_PATIENT)
    call.post({"type": "tool-calls", "toolCallList": [
        {"id": "1", "function": {"name": "review_details", "arguments": {}}},
        {"id": "2", "function": {"name": "save_patient", "arguments": {"caller_confirmed": True}}},
    ]})
    assert all_patients(client) == []
    assert call.tool("save_patient", caller_confirmed=True)["ok"]


def test_a_rejected_correction_blocks_saving_the_old_value(phone):
    call = phone()
    call.tool("record_details", **VALID_PATIENT)
    call.tool("review_details")
    call.tool("record_details", zip_code="787")
    assert not call.tool("save_patient", caller_confirmed=True)["ok"]


def test_existing_patient_is_offered_after_another_field_was_invalid(phone):
    phone().register()
    call = phone()
    result = call.tool("record_details", phone_number="4155550123", date_of_birth="13/45/1985")
    assert "existing_patient" not in result
    assert call.tool("record_details", date_of_birth="03/05/1985")["existing_patient"]
    assert "existing_patient" not in call.tool("record_details", sex="Female")  # offered once


def test_resume_is_offered_after_a_name_correction(phone):
    first = phone()
    first.tool("record_details", first_name="Maria", last_name="Davis", sex="Female")
    first.hang_up()
    call = phone()
    call.tool("record_details", first_name="Maria", last_name="Davies")
    assert call.tool("record_details", last_name="Davis")["unfinished_earlier_call"]


def test_update_writes_only_what_the_caller_changed(client, phone):
    phone().register(insurance_provider="Aetna")
    call = phone()
    call.tool("record_details", phone_number="4155550123")
    call.tool("begin_update", date_of_birth="03/05/1985")
    url = f"/patients/{all_patients(client)[0]['patient_id']}"
    client.put(url, json={"insurance_provider": "Cigna"})  # staff edit during the call
    call.tool("record_details", city="Dallas")
    call.tool("review_details")
    call.tool("save_patient", caller_confirmed=True)
    patient = client.get(url).get_json()["data"]
    assert (patient["city"], patient["insurance_provider"]) == ("Dallas", "Cigna")


def test_second_registration_on_a_call_can_be_resumed(client, phone):
    call = phone()
    call.register()
    call.tool("start_over")
    leo = {"first_name": "Leo", "last_name": "Davis"}
    call.tool("record_details", **leo, date_of_birth="06/01/2015")
    call.hang_up()
    assert phone().tool("record_details", **leo)["unfinished_earlier_call"]
    [maria] = all_patients(client)
    page = client.get(f"/dashboard/patients/{maria['patient_id']}").get_data(as_text=True)
    assert "not registered by phone" not in page


def test_short_surnames_and_numeric_values_are_accepted(phone):
    result = phone().tool("record_details", last_name="Na", zip_code=78701)
    assert result["recorded"] == {"last_name": "Na", "zip_code": "78701"}


def test_dashboard_email_search_does_not_match_phone_digits(client, phone):
    phone().register()
    assert "No patients match" in client.get("/dashboard?q=ann2@x.com").get_data(as_text=True)
    assert "Maria" in client.get("/dashboard?q=(415) 555").get_data(as_text=True)
