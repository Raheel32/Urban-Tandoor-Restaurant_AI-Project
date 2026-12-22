"""Fixes from the QA report of 22 December 2026: an old open day is shown as old, and long waits read as days and hours.
(The empty-login message is tested in test_staff.py.)"""
from datetime import timedelta

import pytest

from app import days as dys, orders
from chatbot.clock import now_pkt
from tests.staffkit import go, header, open_staff_app


def open_day(db, **ago):
    dys.start_day(db, branch="PECHS", opening_float=1000)
    at = now_pkt() - timedelta(**ago)
    db.day_sessions.update_one({}, {"$set": {"opened_at": at.isoformat(timespec="seconds")}})
    return at


@pytest.mark.parametrize("role, words", [("admin", "Close it on the Day Close screen"), ("waiter", "Ask a manager")])
def test_an_old_open_day_is_shown_with_its_date_and_a_warning(monkeypatch, db, role, words):
    opened = open_day(db, days=8, hours=1)
    at = go(open_staff_app(monkeypatch, db, role=role), "Bills")
    assert f"{opened.day} {opened:%b}, {opened:%H:%M}" in header(at) and "ut-chip bad" in header(at)
    assert any("8 d 1 h" in w.value and words in w.value for w in at.warning)


def test_a_day_from_today_has_no_warning(monkeypatch, db):
    open_day(db, minutes=1)
    at = go(open_staff_app(monkeypatch, db), "Bills")
    assert "Day open since" in header(at) and "ut-chip bad" not in header(at)
    assert not any("has been open for" in w.value for w in at.warning)


def test_long_waits_are_shown_in_days_and_hours(monkeypatch, db):
    o = orders.create_order(db, branch="PECHS", order_type="pickup", customer_name="Ali", phone="0300 1234567",
                            items=[{"menu_id": "MENU001", "quantity": 1}])
    orders.change_status(db, o["order_no"], "CONFIRMED", phone_confirmed=True)
    old = (now_pkt() - timedelta(minutes=13215)).isoformat(timespec="seconds")
    db.orders.update_one({"_id": o["order_no"]}, {"$set": {"created_at": old, "status_history": [{"status": "CONFIRMED", "at": old}]}})
    at = go(open_staff_app(monkeypatch, db), "Kitchen")
    assert any("cooking for 9 d 4 h" in e.value for e in at.error)
    at = go(at, "Kitchen display")
    assert any("9 d 4 h" in m.value for m in at.markdown) and any(e.value.startswith("Late by 9 d") for e in at.error)
