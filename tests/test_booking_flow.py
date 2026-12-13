"""The table-booking fixes from the first real use of the app (13 Dec 2026 screenshots):
the AI made up guests/day/time, "yes" did not book in the app, the logged-in number was asked again, the table length
could not be chosen, no answer buttons, and the masked phone lost its stars."""
from datetime import date, datetime, timedelta

import pytest

from app import config, customers
from app import reservations as rsv
from app.main import app
from app.routers.chat import get_chat_llm
from chatbot.agent import split_choices
from chatbot.booking_guard import unsaid
from chatbot.clock import PKT, now_pkt
from chatbot.suggest import quick_replies
from chatbot.tools import ToolBox
from tests.test_chatbot_agent import ScriptedLLM, call, say

NOON = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)          # a Tuesday
WHEN = {"branch": "PECHS", "date": "2026-11-17", "time": "19:30", "party_size": 4}
GUEST = {**WHEN, "guest_name": "Ali Khan", "phone": "0300 1234567"}


# ------------------------------------------------------------------ the guard: only what the guest said
NOW = datetime(2026, 12, 13, 4, 22)                         # the screenshots: Sunday 13 Dec, 04:22


@pytest.mark.parametrize("said, details, missing", [
    # the real chat: the guest only named the branch, the AI invented "2 guests, today, 20:00"
    ("Table book karni hai | gulshan iqbal", {"date": "2026-12-13", "time": "20:00", "party_size": 2},
     ["date", "time", "party_size"]),
    ("14th dec 2026 at 21:00 for 60 mins for 4 person", {"date": "2026-12-14", "time": "21:00", "party_size": 4,
                                                        "stay_minutes": 60}, []),
    ("kal raat aath baje chaar log", {"date": "2026-12-14", "time": "20:00", "party_size": 4}, []),
    ("book kar do kal 8 baje, hum dono", {"date": "2026-12-14", "time": "20:00", "party_size": 2}, []),
    ("monday 9pm 6 people dedh ghanta", {"date": "2026-12-14", "time": "21:00", "party_size": 6, "stay_minutes": 90}, []),
    ("aaj 7:30 pm table for 3, 2 hours", {"date": "2026-12-13", "time": "19:30", "party_size": 3, "stay_minutes": 120}, []),
    ("peer ko do baje, 5 afraad", {"date": "2026-12-14", "time": "14:00", "party_size": 5}, []),
    ("2026-12-20 19:00 for 2", {"date": "2026-12-20", "time": "19:00", "party_size": 2}, []),
    ("aaj 06:30 for 2", {"date": "2026-12-13", "time": "06:30", "party_size": 2}, []),
    # words that look like numbers but are not: "ek table", "kar do" are no group size
    ("ek table book kar do kal 8 baje", {"date": "2026-12-14", "time": "20:00", "party_size": 2}, ["party_size"]),
    ("kal 8 baje 4 log", {"date": "2026-12-15", "time": "20:00", "party_size": 4}, ["date"]),       # kal != day after
    ("kal 8 baje 4 log", {"date": "2026-12-14", "time": "20:00", "party_size": 4, "stay_minutes": 120}, ["stay_minutes"]),
])
def test_the_guard_only_accepts_what_the_guest_said(said, details, missing):
    assert unsaid(said, now=NOW, **details) == missing


def test_tools_refuse_invented_details_and_say_what_to_ask(db):
    tb = ToolBox(db, now_fn=lambda: NOON)
    tb.guest_said = "Table book karni hai | PECHS"
    for tool in ("check_tables", "review_booking"):
        out = tb.call(tool, GUEST if tool == "review_booking" else WHEN)
        assert out["missing"] == ["date", "time", "party_size"] and "Do not guess" in out["error"]
    tb.guest_said = "aaj saade 7 baje, hum 4 log hain"
    assert tb.call("check_tables", WHEN)["available"] is True
    assert tb.call("review_booking", GUEST)["status"] == "NOT BOOKED YET"
    tb.guest_said = None                                           # not from a chat (scripts, staff): no guard
    assert tb.call("check_tables", WHEN)["available"] is True


# ------------------------------------------------------------------ table length: 60 / 90 / 120
def test_the_guest_can_choose_how_long(db):
    assert rsv.stay_minutes(4) == 90 and rsv.stay_minutes(4, 60) == 60 and rsv.stay_minutes(2, "120") == 120
    with pytest.raises(rsv.ReservationError, match="60 / 90 / 120"):
        rsv.stay_minutes(4, 45)
    res = rsv.create_reservation(db, now_fn=lambda: NOON, stay_minutes_wanted=60, **GUEST)
    assert res["stay_minutes"] == 60 and res["end"].endswith("20:30:00+05:00")
    tb = ToolBox(db, now_fn=lambda: NOON)
    tb.guest_said = "aaj 7:30 pm, 4 log, 2 ghante ke liye"
    review = tb.call("review_booking", {**GUEST, "phone": "0321 5550123", "stay_minutes": 120})["review"]
    assert review["table_for"].startswith("120 minutes") and "15 minutes late" in review["if_late"]
    tb.guest_said = "aaj 7:30 pm, 4 log"                         # a length the guest never asked for
    assert tb.call("review_booking", {**GUEST, "stay_minutes": 60})["missing"] == ["stay_minutes"]
    usual = tb.call("review_booking", {**GUEST, "phone": "0333 4445556"})["review"]
    assert usual["table_for"].startswith("90 minutes")


def test_staff_api_can_book_a_chosen_length(client):
    body = {**GUEST, "date": (now_pkt() + timedelta(days=2)).date().isoformat(), "time": "19:00",
            "stay_minutes_wanted": 120}
    r = client.post("/reservations", json=body)
    assert r.status_code in (200, 201), r.text
    assert r.json()["stay_minutes"] == 120


# ------------------------------------------------------------------ logged in: name and number are known
def test_a_logged_in_guest_is_not_asked_for_name_or_number(db):
    customers.register(db, phone="0312 1119991", name="Rahil Rafiq Ahmed", pin="4826")
    tb = ToolBox(db, now_fn=lambda: NOON)
    tb.guest_said = "aaj 7:30 pm, 4 log"
    assert "mobile number" in tb.call("review_booking", WHEN)["error"]              # a guest: still asked
    tb.account = customers.get(db, "0312 1119991")
    review = tb.call("review_booking", WHEN)["review"]
    assert review["name"] == "Rahil Rafiq Ahmed" and review["phone"] == "+92 3** *** 9991"


# ------------------------------------------------------------------ answer buttons
def test_answer_buttons_are_taken_out_of_the_text():
    text, choices = split_choices("PECHS pe book karein ya Gulshan-e-Iqbal?\n[[choices: PECHS | Gulshan-e-Iqbal]]")
    assert text == "PECHS pe book karein ya Gulshan-e-Iqbal?" and choices == ["PECHS", "Gulshan-e-Iqbal"]
    assert split_choices("Kitne log? [[Choices: 2 | 4 | 6 | 8 | 10]]")[1] == ["2", "4", "6", "8"]
    assert split_choices("Call 03001234567 [[choices: 03001234567 | www.x.com | Haan | haan]]")[1] == ["Haan"]
    assert split_choices("No buttons here.") == ("No buttons here.", [])


def test_buttons_follow_the_booking():
    base = dict(branches=[{"_id": "UTG-KHI-001", "branch_name": "PECHS"}], cart_summary={"lines": []},
                branch_id="UTG-KHI-001")
    assert [q["value"] for q in quick_replies(**base, booking_review=True)] == ["Haan, book karo", "Kuch change karna hai"]
    asked = quick_replies(**base, choices=["PECHS", "Gulshan-e-Iqbal"])
    assert [(q["label"], q["action"]) for q in asked] == [("PECHS", "send"), ("Gulshan-e-Iqbal", "send")]
    labels = [q["label"] for q in quick_replies(**base, booking_talk=True)]
    assert "Table book karni hai" not in labels                  # not offered again in the middle of booking
    assert "Table book karni hai" in [q["label"] for q in quick_replies(**base)]


def test_the_rules_tell_the_ai_about_language_length_and_branch(db):
    from chatbot.agent import ChatAgent
    prompt = ChatAgent(ScriptedLLM([]), ToolBox(db)).system_prompt()
    for must in ("Reply in the language of the customer's LAST message", "[[choices:", "NEVER fill in a day, time",
                 "60 / 90 / 120", "do not say \"cancelled\"", "say in your first answer which branch"):
        assert must in prompt, must


# ------------------------------------------------------------------ the app: "haan" books (the summary is kept)
@pytest.fixture()
def api(client):
    llm = ScriptedLLM([])
    app.dependency_overrides[get_chat_llm] = lambda: llm
    return client, llm


def test_in_the_app_yes_books_the_table(api, db):
    client, llm = api
    customers.register(db, phone="0312 1119991", name="Rahil Rafiq Ahmed", pin="4826")
    token = client.post("/customer/login", json={"phone": "0312 1119991", "pin": "4826"}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    sid = client.post("/chat/session", json={}, headers=headers).json()["sid"]
    tomorrow = (now_pkt() + timedelta(days=1)).date().isoformat()
    want = {"branch": "PECHS", "date": tomorrow, "time": "20:00", "party_size": 4}

    llm.script += [call(("review_booking", want)),
                   say("Kal 8 baje, 4 log, PECHS. Table 90 minute ke liye. Book kar doon?\n[[choices: Haan | Nahi]]")]
    out = client.post(f"/chat/{sid}/message", headers=headers, json={"text": "kal 8 baje 4 log PECHS"}).json()
    assert out["reply"]["text"].endswith("Book kar doon?") and "[[" not in out["reply"]["text"]
    assert [q["value"] for q in out["suggestions"]["quick_replies"]] == ["Haan, book karo", "Kuch change karna hai"]
    assert db.reservations.count_documents({}) == 0

    llm.script += [call(("confirm_booking", {})), say("Ho gaya! Booking RES-2026-000001.")]
    out = client.post(f"/chat/{sid}/message", headers=headers, json={"text": "han bhai han kerle"}).json()
    assert db.reservations.count_documents({}) == 1                  # the summary survived between the two requests
    res = db.reservations.find_one()
    assert res["guest"]["phone"] == "+923121119991" and res["guest"]["name"] == "Rahil Rafiq Ahmed"
    assert out["bookings"] == [res["reservation_no"]]


def test_the_ai_buttons_reach_the_app(api):
    client, llm = api
    sid = client.post("/chat/session", json={}).json()["sid"]
    llm.script.append(say("Kis branch pe? PECHS ya Gulshan-e-Iqbal?\n[[choices: PECHS | Gulshan-e-Iqbal]]"))
    out = client.post(f"/chat/{sid}/message", json={"text": "Table book karni hai"}).json()
    assert out["reply"]["text"] == "Kis branch pe? PECHS ya Gulshan-e-Iqbal?"
    assert [q["label"] for q in out["suggestions"]["quick_replies"]] == ["PECHS", "Gulshan-e-Iqbal"]
    again = client.post("/chat/session", json={"sid": sid}).json()["messages"][-1]["text"]
    assert "[[" not in again                                          # the saved chat has no marker either
