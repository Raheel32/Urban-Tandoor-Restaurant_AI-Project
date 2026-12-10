"""Table booking through the chatbot (review -> confirm in a later message), the customer page and the staff Floor/Reservations."""
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import config
from app import reservations as rsv
from chatbot import factory
from chatbot.agent import ChatAgent
from chatbot.clock import PKT, now_pkt
from chatbot.sessions import SessionStore
from chatbot.tools import BOOKING_TOOL_NAMES, ToolBox
from tests.test_chatbot_agent import ScriptedLLM, call, say

ROOT = Path(__file__).resolve().parents[1]
NOON = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)
WHEN = {"branch": "PECHS", "date": "2026-11-17", "time": "19:30", "party_size": 4}
GUEST = {**WHEN, "guest_name": "Ali Khan", "phone": "0300 1234567"}


@pytest.fixture()
def tb(db):
    return ToolBox(db, now_fn=lambda: NOON, session_id="session-abcdefgh12345")


# ------------------------------------------------------------------ tools
def test_check_tables_says_yes_or_offers_times_without_naming_tables(tb, db):
    out = tb.call("check_tables", WHEN)
    assert out["available"] is True and "tables" not in out
    for t in rsv.list_tables(db, "UTG-KHI-001")[1:]:
        rsv.update_table(db, t["table_id"], active=False)
    rsv.create_reservation(db, now_fn=lambda: NOON, **{**GUEST, "phone": "03009999999"})
    full = tb.call("check_tables", WHEN)
    assert full["available"] is False and "21:30" in full["alternatives"]
    assert "every 30 minutes" in tb.call("check_tables", {**WHEN, "time": "19:10"})["error"]


def test_booking_needs_a_review_and_a_new_guest_message(tb, db):
    assert "no reviewed booking" in tb.call("confirm_booking")["error"]
    review = tb.call("review_booking", GUEST)
    assert review["status"] == "NOT BOOKED YET" and review["review"]["phone"] == "+92 3** *** 4567"
    assert "not confirmed yet" in tb.call("confirm_booking")["error"] and db.reservations.count_documents({}) == 0
    tb.turn += 1
    out = tb.call("confirm_booking")
    assert out["booked"] and out["booking"]["reservation_no"] == "RES-2026-000001"
    assert out["booking"]["please_arrive_by"] == "19:45" and tb.bookings == ["RES-2026-000001"]
    assert db.reservations.find_one({"_id": "RES-2026-000001"})["session_id"] == "session-abcdefgh12345"
    assert "no reviewed booking" in tb.call("confirm_booking")["error"]


def test_a_full_time_comes_back_with_free_times(tb, db):
    for t in rsv.list_tables(db, "UTG-KHI-001")[1:]:
        rsv.update_table(db, t["table_id"], active=False)
    rsv.create_reservation(db, now_fn=lambda: NOON, **{**GUEST, "phone": "03009999999"})
    out = tb.call("review_booking", GUEST)
    assert "no table for 4" in out["error"] and "21:30" in out["free_times"]


def test_my_bookings_and_cancel(tb, db):
    tb.call("review_booking", GUEST)
    tb.turn += 1
    no = tb.call("confirm_booking")["booking"]["reservation_no"]
    assert tb.call("my_bookings")["bookings"][0]["status_text"] == "Confirmed"
    assert "made in this chat" in tb.call("cancel_booking", {"reservation_no": "RES-2026-000777"})["error"]
    assert tb.call("cancel_booking", {"reservation_no": no})["booking"]["status"] == "CANCELLED"


def test_booking_can_be_switched_off(db, monkeypatch):
    monkeypatch.setattr(config, "RESERVATIONS_ENABLED", False)
    box = ToolBox(db)
    assert not BOOKING_TOOL_NAMES & {s["name"] for s in box.specs()}
    assert "Unknown tool" in box.call("check_tables", WHEN)["error"]
    assert "cannot be booked in this chat" in ChatAgent(ScriptedLLM([]), box).system_prompt()


# ------------------------------------------------------------------ agent
def test_chat_flow_the_model_cannot_skip_the_confirmation(db):
    llm = ScriptedLLM([
        call(("review_booking", GUEST), ("confirm_booking", {})),
        say("Table for 4 at PECHS, Tue 17 Nov at 19:30. Shall I book it?"),
        call(("confirm_booking", {})),
        say("Booked: RES-2026-000001. Please arrive by 19:45."),
    ])
    agent = ChatAgent(llm, ToolBox(db, now_fn=lambda: NOON), now_fn=lambda: NOON)
    first = agent.chat("table for 4 tonight 7:30 at PECHS, Ali Khan 03001234567")
    assert "not confirmed yet" in first.tool_log[-1]["result"]["error"] and db.reservations.count_documents({}) == 0
    assert "TABLE BOOKINGS" in agent.system_prompt() and "up to 12 guests" in agent.system_prompt()
    second = agent.chat("yes please")
    assert second.tool_log[0]["result"]["booked"] and "RES-2026-000001" in agent.system_prompt()


def test_booking_numbers_survive_a_resume(db):
    agent = ChatAgent(ScriptedLLM([]), ToolBox(db))
    agent.toolbox.bookings = ["RES-2026-000001"]
    state = agent.export_state()
    fresh = ChatAgent(ScriptedLLM([]), ToolBox(db))
    fresh.import_state({**state, "bookings": state["bookings"] + ["ORD-2026-000001", None]})
    assert fresh.toolbox.bookings == ["RES-2026-000001"] and fresh.toolbox.booking_review is None
    fresh.reset()
    assert fresh.toolbox.bookings == []


# ------------------------------------------------------------------ customer page
def _next_slot(minutes_ahead=90):
    t = now_pkt() + timedelta(minutes=minutes_ahead)
    t = t.replace(second=0, microsecond=0) + timedelta(minutes=(30 - t.minute % 30) % 30)
    return t


def test_customer_page_shows_the_booking_in_the_sidebar(monkeypatch, db):
    from streamlit.testing.v1 import AppTest
    when = _next_slot()
    guest = {"branch": "PECHS", "date": when.date().isoformat(), "time": when.strftime("%H:%M"), "party_size": 2,
             "guest_name": "Ali Khan", "phone": "03001234567"}
    llm = ScriptedLLM([call(("review_booking", guest)), say("Shall I book it?"),
                       call(("confirm_booking", {})), say("Booked.")])
    monkeypatch.setattr(factory, "build_agent", lambda: ChatAgent(llm, ToolBox(db)))
    monkeypatch.setattr(factory, "build_store", lambda: SessionStore(db))
    monkeypatch.setenv("MIN_SECONDS_BETWEEN_MESSAGES", "0")
    at = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=30).run()
    at.chat_input[0].set_value("table for 2").run()
    at.chat_input[0].set_value("yes").run()
    assert not at.exception
    sidebar = " ".join(m.value for m in at.sidebar.markdown)
    assert "RES-2026-000001" in sidebar and "Confirmed" in sidebar and "2 guests" in sidebar


# ------------------------------------------------------------------ staff app
def staff(monkeypatch, db):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr("app.db.get_db", lambda: db)
    monkeypatch.setattr(config, "STAFF_ACCESS_CODE", "")
    monkeypatch.setenv("STAFF_REFRESH_SECONDS", "0")
    return AppTest.from_file(str(ROOT / "staff_app.py"), default_timeout=30).run()


def test_staff_floor_seats_a_walk_in_and_clears_the_table(monkeypatch, db):
    at = staff(monkeypatch, db)
    at.sidebar.radio(key="view").set_value("Floor").run()
    assert not at.exception and at.title[0].value == "Floor · PECHS"
    at.number_input(key="wi_party").set_value(3).run()
    at.text_input(key="wi_name").set_value("Hamza").run()
    at.button(key="wi_go").click().run()
    res = db.reservations.find_one({"source": "walk_in"})
    assert res["status"] == "SEATED" and res["guest"]["name"] == "Hamza" and any("Walk-in seated" in s.value for s in at.success)
    at.button(key=f"clear_{res['_id']}_{res['table_nos'][0]}").click().run()
    assert db.reservations.find_one({"_id": res["_id"]})["status"] == "COMPLETED"


def test_staff_reservations_take_a_phone_booking_then_seat_it(monkeypatch, db):
    at = staff(monkeypatch, db)
    at.sidebar.radio(key="view").set_value("Reservations").run()
    when = _next_slot(30)
    at.date_input(key="res_day").set_value(when.date()).run()
    at.date_input(key="nb_date").set_value(when.date()).run()
    at.selectbox(key="nb_time").set_value(when.strftime("%H:%M")).run()
    at.number_input(key="nb_party").set_value(4).run()
    at.text_input(key="nb_name").set_value("Sara Ahmed").run()
    at.text_input(key="nb_phone").set_value("03211234567").run()
    at.button(key="nb_go").click().run()
    assert not at.error, [e.value for e in at.error]
    res = db.reservations.find_one({"source": "staff"})
    assert res["status"] == "BOOKED" and res["guest"]["phone"] == "+923211234567"
    assert any(res["_id"] in m.value for m in at.markdown)
    at.button(key=f"r_seat_{res['_id']}").click().run()
    assert db.reservations.find_one({"_id": res["_id"]})["status"] == "SEATED"


def test_staff_booking_shows_only_tables_that_fit_and_books_the_one_picked(monkeypatch, db):
    at = staff(monkeypatch, db)
    at.sidebar.selectbox(key="branch").set_value("Gulshan-e-Iqbal").run()
    at.sidebar.radio(key="view").set_value("Reservations").run()
    when = _next_slot(60)
    at.date_input(key="res_day").set_value(when.date()).run()
    at.date_input(key="nb_date").set_value(when.date()).run()
    at.selectbox(key="nb_time").set_value(when.strftime("%H:%M")).run()
    at.number_input(key="nb_party").set_value(6).run()
    picks = sorted(b.key for b in at.button if b.key and b.key.startswith("nb_pick_"))
    assert picks == sorted(f"nb_pick_{n}" for n in range(17, 25))          # only the 6-seat tables
    at.number_input(key="nb_party").set_value(4).run()
    assert len([b for b in at.button if b.key and b.key.startswith("nb_pick_")]) == 16
    at.number_input(key="nb_party").set_value(6).run()
    at.text_input(key="nb_name").set_value("Sara Ahmed").run()
    at.text_input(key="nb_phone").set_value("03211234567").run()
    at.button(key="nb_pick_20").click().run()
    res = db.reservations.find_one({"source": "staff"})
    assert res["table_nos"] == [20] and res["party_size"] == 6
    assert "nb_pick_20" not in [b.key for b in at.button]                   # now taken at that time


def test_staff_walk_in_picker_seats_at_the_table_picked(monkeypatch, db):
    at = staff(monkeypatch, db)
    at.sidebar.radio(key="view").set_value("Floor").run()
    at.number_input(key="wi_party").set_value(4).run()
    assert len([b for b in at.button if b.key and b.key.startswith("wi_pick_")]) >= 1
    at.button(key="wi_pick_7").click().run()
    res = db.reservations.find_one({"source": "walk_in"})
    assert res["table_nos"] == [7] and res["status"] == "SEATED"
