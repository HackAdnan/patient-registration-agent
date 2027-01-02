from datetime import date, datetime, timedelta

import pytest

from app.services import appointments

from .conftest import VALID_PATIENT


@pytest.fixture(autouse=True)
def friday(monkeypatch):
    monkeypatch.setattr(appointments, "clinic_today", lambda: date(2027, 1, 8))


def test_offers_the_next_weekday_openings_after_registration(phone):
    call = phone()
    assert not call.tool("find_appointment_times")["ok"]  # not registered yet
    call.tool("record_details", **VALID_PATIENT)
    assert not call.tool("book_appointment", slot="2027-01-11T09:00")["ok"]  # nor saved yet

    call.tool("review_details")
    assert "first appointment" in call.tool("save_patient", caller_confirmed=True)["next"]
    times = call.tool("find_appointment_times")["open_times"]
    assert [t["slot"] for t in times] == ["2027-01-11T09:00", "2027-01-11T10:30", "2027-01-11T13:00"]
    assert times[0]["say"] == "Monday, January 11 at 9:00 AM"


def test_respects_the_callers_preferred_day_and_time(phone):
    call = phone()
    call.register()
    times = call.tool("find_appointment_times", earliest_date="01/13/2027", part_of_day="afternoon")
    assert [t["slot"] for t in times["open_times"]] == [
        "2027-01-13T13:00", "2027-01-13T14:30", "2027-01-13T16:00"]
    assert not call.tool("find_appointment_times", earliest_date="12/01/2027")["ok"]


def test_a_booked_time_is_not_offered_or_given_to_anyone_else(phone):
    first, second = phone(), phone(caller="+12125550100")
    first.register()
    assert "January 11 at 9:00 AM" in first.tool("book_appointment", slot="2027-01-11T09:00")["next"]
    second.register(first_name="Leo", phone_number="2125550100")
    assert second.tool("find_appointment_times")["open_times"][0]["slot"] == "2027-01-11T10:30"
    assert not second.tool("book_appointment", slot="2027-01-11T09:00")["ok"]


@pytest.mark.parametrize("slot", ["soon", "2027-01-09T09:00", "2027-01-11T09:15", "2027-01-04T09:00",
                                  "2029-01-08T09:00", "2027-01-11T09:00+05:00"])
def test_rejects_times_the_clinic_does_not_offer(phone, slot):
    call = phone()
    call.register()
    assert not call.tool("book_appointment", slot=slot)["ok"]


def test_returning_patient_can_move_their_appointment_without_a_read_back(client, phone):
    call = phone()
    call.register()
    call.tool("book_appointment", slot="2027-01-11T09:00")

    again = phone()
    again.tool("record_details", phone_number=VALID_PATIENT["phone_number"])
    again.tool("begin_update", date_of_birth=VALID_PATIENT["date_of_birth"])
    assert again.tool("book_appointment", slot="2027-01-12T16:00")["ok"]
    again.hang_up(transcript="AI: You're booked. Take care. Goodbye!\nUser: Bye")

    [patient] = client.get("/patients").get_json()["data"]
    page = client.get(f"/dashboard/patients/{patient['patient_id']}").get_data(as_text=True)
    assert "Tuesday, January 12 at 4:00 PM" in page and "January 11" not in page
    review = client.get(f"/dashboard/calls/{again.id}").get_data(as_text=True)
    assert "Appointment" in review and "3 of 3" in review


def test_call_review_shows_what_was_done_and_missed(client, phone):
    good, rushed = phone(), phone(caller="+12125550100")
    good.register()
    assert "Call review" not in client.get(f"/dashboard/calls/{good.id}-x").get_data(as_text=True)
    good.hang_up(transcript="AI: You're all set, Maria.\nUser: Thanks\nAI: Take care. Goodbye!")
    assert "5 of 5" in client.get(f"/dashboard/calls/{good.id}").get_data(as_text=True)

    no_transcript = phone(caller="+13125550100")
    no_transcript.register(first_name="Ana", phone_number="3125550100")
    no_transcript.hang_up(transcript=None)
    assert "3 of 3" in client.get(f"/dashboard/calls/{no_transcript.id}").get_data(as_text=True)

    rushed.tool("record_details", first_name="Tom")
    assert "Call review" not in client.get(f"/dashboard/calls/{rushed.id}").get_data(as_text=True)
    rushed.hang_up(transcript="AI: Hi\nUser: Tom")
    page = client.get(f"/dashboard/calls/{rushed.id}").get_data(as_text=True)
    assert "Registration, not finished" in page and "0 of 5" in page


def test_booking_window_is_relative_to_today():
    assert appointments.BOOKING_WINDOW > timedelta(days=30)
    assert appointments.describe(datetime(2027, 1, 5, 14, 30)) == "Tuesday, January 5 at 2:30 PM"
