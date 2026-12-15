"""Opening hours (app/hours.py): 24/7 by default, weekly hours that pass midnight, closed dates, the manager's "close now",
the last-order cut-off, and what that means for chat/app orders, pickup times, bookings, the app API and the staff screen."""
from datetime import datetime, timedelta

import pytest

from app import hours as hrs
from app import orders as svc
from app import reservations as rsv
from chatbot.clock import PKT
from chatbot.tools import ToolBox
from tests.test_chat_api import PICKUP, api, chat_with_biryani, llm  # noqa: F401  (fixtures)

PECHS, GULSHAN = "UTG-KHI-001", "UTG-KHI-002"
TUE_3PM = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)           # a Tuesday
LUNCH_TO_2AM = {d: {"open": "12:00", "close": "02:00"} for d in hrs.DAYS}


def clock(dt):
    return lambda: dt


def chat_order(db, at, branch="PECHS", **changes):
    details = dict(branch=branch, order_type="pickup", customer_name="Ali Khan", phone="0300 1234567",
                   items=[{"menu_id": "MENU001", "quantity": 2}])
    details.update(changes)
    return svc.create_order(db, source="chat", now_fn=clock(at), **details)


# ------------------------------------------------------------------ the rules
def test_24_7_by_default(db):
    s = hrs.status(db, PECHS, now_fn=clock(TUE_3PM))
    assert s["open"] and s["accepting"] and s["text"] == "Open 24 hours" and s["closes_at"] is None


def test_weekly_hours_pass_midnight_and_stop_orders_before_closing(db):
    hrs.set_week(db, "PECHS", always_open=False, week=LUNCH_TO_2AM, by="Asif")
    morning = hrs.status(db, PECHS, now_fn=clock(TUE_3PM.replace(hour=10)))
    assert not morning["open"] and morning["text"] == "Closed, opens 12:00 PM"
    night = hrs.status(db, PECHS, now_fn=clock(TUE_3PM.replace(hour=23, minute=50)))
    assert night["accepting"] and night["text"] == "Open, closes tomorrow 2:00 AM"
    after_midnight = hrs.status(db, PECHS, now_fn=clock(TUE_3PM.replace(hour=1, minute=40) + timedelta(days=1)))
    assert after_midnight["open"] and not after_midnight["accepting"]          # the last 30 minutes: no new orders
    assert "last orders were until 1:30 AM" in after_midnight["text"]


def test_a_closed_day_and_a_closed_date(db):
    week = {**LUNCH_TO_2AM, "mon": {"closed": True}}
    hrs.set_week(db, "PECHS", always_open=False, week=week)
    monday = datetime(2026, 11, 23, 15, 0, tzinfo=PKT)
    assert hrs.status(db, PECHS, now_fn=clock(monday))["text"] == "Closed, opens tomorrow 12:00 PM"
    hrs.set_week(db, "PECHS", always_open=True)
    hrs.add_closed_date(db, "PECHS", "2026-11-18", "Staff training", now_fn=clock(TUE_3PM))
    wednesday = hrs.status(db, PECHS, now_fn=clock(TUE_3PM + timedelta(days=1)))
    assert not wednesday["open"] and wednesday["reason"] == "Staff training" and "opens tomorrow 12:00 AM" in wednesday["text"]
    hrs.remove_closed_date(db, "PECHS", "2026-11-18")
    assert hrs.status(db, PECHS, now_fn=clock(TUE_3PM + timedelta(days=1)))["open"]


def test_bad_hours_are_refused(db):
    with pytest.raises(hrs.HoursError, match="time like 12:00"):
        hrs.set_week(db, "PECHS", always_open=False, week={**LUNCH_TO_2AM, "tue": {"open": "noon", "close": "2"}})
    with pytest.raises(hrs.HoursError, match="Every day is closed"):
        hrs.set_week(db, "PECHS", always_open=False, week={d: {"closed": True} for d in hrs.DAYS})
    with pytest.raises(hrs.HoursError, match="in the past"):
        hrs.add_closed_date(db, "PECHS", "2026-01-01", now_fn=clock(TUE_3PM))


# ------------------------------------------------------------------ customer orders
def test_close_now_stops_chat_orders_but_not_staff_orders(db):
    hrs.close_now(db, "PECHS", minutes=60, reason="gas issue", by="Asif", now_fn=clock(TUE_3PM))
    with pytest.raises(svc.OrderError) as closed:
        chat_order(db, TUE_3PM + timedelta(minutes=10))
    message = str(closed.value)
    assert closed.value.status == 409 and "PECHS is closed right now (gas issue)" in message
    assert "opens 4:00 PM" in message and "Gulshan-e-Iqbal is open" in message
    staff = svc.create_order(db, source="staff", branch="PECHS", order_type="pickup", customer_name="Walk in",
                             phone="0300 1234567", items=[{"menu_id": "MENU001", "quantity": 1}],
                             now_fn=clock(TUE_3PM + timedelta(minutes=10)))
    assert staff["status"] == "PENDING"                                     # the counter is not stopped
    assert chat_order(db, TUE_3PM + timedelta(minutes=61), phone="0300 7654321")["order_no"]   # reopened by itself
    hrs.close_now(db, "PECHS", minutes=60, reason="rush", now_fn=clock(TUE_3PM + timedelta(hours=2)))
    hrs.reopen(db, "PECHS", by="Asif")
    assert hrs.status(db, PECHS, now_fn=clock(TUE_3PM + timedelta(hours=2)))["accepting"]
    assert db["activity_log"].count_documents({"action": {"$regex": "^hours."}}) == 3


def test_a_pickup_later_must_be_while_open(db):
    hrs.set_week(db, "PECHS", always_open=False, week={d: {"open": "12:00", "close": "16:00"} for d in hrs.DAYS})
    with pytest.raises(svc.OrderError, match="closes at 4:00 PM"):
        chat_order(db, TUE_3PM, pickup_time="16:30")
    assert chat_order(db, TUE_3PM, pickup_time="15:25")["pickup_at"].startswith("2026-11-17T15:25")


def test_the_chat_tools_tell_the_customer(db):
    hrs.close_now(db, "PECHS", minutes=60, reason="kitchen very busy", now_fn=clock(TUE_3PM))
    tb = ToolBox(db, now_fn=clock(TUE_3PM))
    chosen = tb.call("set_branch", {"branch": "PECHS"})
    assert "Closed for now (kitchen very busy)" in chosen["hours"] and "not taking orders" in chosen["note"]
    info = tb.call("get_restaurant_info", {})
    pechs = next(b for b in info["branches"] if b["name"] == "PECHS")
    assert pechs["open_now"] is False and pechs["hours"] == "Open 24 hours, every day."
    tb.cart.add_item("MENU001", 1)
    r = tb.call("review_order", {"order_type": "pickup", "customer_name": "Ali", "phone": "03001234567"})
    assert "closed right now" in r["error"]


# ------------------------------------------------------------------ bookings
def test_bookings_must_fit_in_the_opening_hours(db):
    hrs.set_week(db, "PECHS", always_open=False, week={d: {"open": "12:00", "close": "23:00"} for d in hrs.DAYS})
    when = dict(branch="PECHS", date="2026-11-18", party_size=2, guest_name="Ali", phone="03001234567")
    with pytest.raises(rsv.ReservationError, match="closes at 11:00 PM"):
        rsv.prepare_booking(db, time="22:30", now_fn=clock(TUE_3PM), **when)
    with pytest.raises(rsv.ReservationError, match="closed then"):
        rsv.prepare_booking(db, time="11:00", now_fn=clock(TUE_3PM), **when)
    assert rsv.prepare_booking(db, time="21:30", now_fn=clock(TUE_3PM), **when)["time"] == "21:30"
    assert rsv.prepare_booking(db, time="22:30", staff=True, now_fn=clock(TUE_3PM), **when)    # staff may still book
    hrs.add_closed_date(db, "PECHS", "2026-11-18", "Eid", now_fn=clock(TUE_3PM))
    with pytest.raises(rsv.ReservationError, match="closed then \\(Eid\\)"):
        rsv.prepare_booking(db, time="20:00", now_fn=clock(TUE_3PM), **when)
    assert rsv.availability(db, branch="PECHS", date="2026-11-17", time="22:30", party_size=2,
                            now_fn=clock(TUE_3PM))["available"] is False


# ------------------------------------------------------------------ the app API
def test_the_app_sees_open_or_closed(api, db):
    branches = api.get("/chat/branches").json()
    pechs = next(b for b in branches if b["id"] == PECHS)
    assert pechs["open"] is True and pechs["status_text"] == "Open 24 hours" and pechs["hours_text"]
    sid, _ = chat_with_biryani(api)
    hrs.close_now(db, "PECHS", minutes=60, reason="gas issue")
    pechs = next(b for b in api.get("/chat/branches").json() if b["id"] == PECHS)
    assert pechs["open"] is False and "gas issue" in pechs["status_text"]
    r = api.post(f"/chat/{sid}/checkout/review", json=PICKUP)
    assert r.status_code == 422 and "PECHS is closed right now (gas issue)" in r.json()["detail"]


# ------------------------------------------------------------------ the staff screen
def test_the_opening_hours_screen(monkeypatch, db):
    from tests.staffkit import open_staff_app
    at = open_staff_app(monkeypatch, db, username="asif", name="Asif", role="manager")
    at.sidebar.radio(key="view").set_value("Opening hours").run()
    assert not at.exception and "Open 24 hours" in at.markdown[0].value + "".join(m.value for m in at.markdown)
    at.text_input(key="hours_close_reason").set_value("gas issue")
    at.button(key="hours_close_now").click().run()
    assert not at.exception and hrs.get_hours(db, PECHS)["closed_now"]["reason"] == "gas issue"
    assert any("Closed for now" in c.value for c in at.sidebar.caption)
    at.button(key="hours_reopen").click().run()
    assert hrs.get_hours(db, PECHS)["closed_now"] is None
    at.toggle(key="hours_247").set_value(False).run()
    at.button(key="hours_save_week").click().run()
    assert not at.exception and hrs.get_hours(db, PECHS)["always_open"] is False
    cashier = open_staff_app(monkeypatch, db, username="sana", name="Sana", role="cashier")
    assert "Opening hours" not in cashier.sidebar.radio(key="view").options
