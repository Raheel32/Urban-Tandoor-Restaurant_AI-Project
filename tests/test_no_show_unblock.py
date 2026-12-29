"""A number with too many no-shows: a clear message for the guest, and a button for staff (docs/RESERVATIONS.md)."""
from datetime import timedelta

import pytest

from app import config, reservations as rsv
from tests.test_dash import GULSHAN, PECHS, As, admin  # noqa: F401

PHONE = "0332 3126957"


def book(db, days=1, branch=PECHS, **kw):
    d = (rsv.now_pkt() + timedelta(days=days)).date().isoformat()
    return rsv.create_reservation(db, branch=branch, date=d, time="21:00", party_size=8, guest_name="Peter", phone=PHONE, **kw)


@pytest.fixture
def blocked(db):
    rsv.ensure_tables(db)
    for i, branch in enumerate((PECHS, GULSHAN)):
        res = book(db, days=i + 1, branch=branch)
        db["reservations"].update_one({"_id": res["reservation_no"]}, {"$set": {"status": "NO_SHOW"}})
    return db["reservations"].find_one()["guest"]["phone"]


def test_the_message_names_the_number_and_not_the_time(db, blocked):
    with pytest.raises(rsv.ReservationError) as e:
        book(db)
    assert "number cannot book online" in str(e.value) and "not the day or time" in str(e.value)
    assert config.RESTAURANT_PHONE in str(e.value) and "miss" not in str(e.value)      # why is the staff's business
    assert book(db, staff=True)                                                         # staff can always book


def test_staff_allow_the_number_again(client, db, blocked, admin):
    rows = admin.get("reservations").json()["blocked"]
    assert [r["phone"] for r in rows] == [blocked] and len(rows[0]["missed"]) == 2
    assert As(client, db, "waiter").do("booking.allow", phone=blocked).status_code == 403
    assert admin.do("booking.allow", phone="+923000000000").status_code == 409
    assert admin.do("booking.allow", phone=blocked).status_code == 200
    assert admin.do("booking.allow", phone=blocked).status_code == 409
    assert admin.get("reservations").json()["blocked"] == []
    assert db["reservations"].count_documents({"status": "NO_SHOW"}) == 2                # the history stays
    res = book(db, days=3)
    db["reservations"].update_one({"_id": res["reservation_no"]}, {"$set": {"status": "NO_SHOW"}})
    assert not rsv.is_blocked(db, blocked, rsv.now_pkt())                                # one new one is not two


def test_the_rule_can_be_switched_off(db, blocked, monkeypatch):
    monkeypatch.setattr(config, "RES_NO_SHOW_LIMIT", 0)
    assert book(db) and rsv.blocked_numbers(db, PECHS) == []


def test_the_ai_gets_the_clear_reason(db, blocked):
    from chatbot.tools import ToolBox
    d = (rsv.now_pkt() + timedelta(days=1)).date().isoformat()
    box = ToolBox(db)
    box._unsaid = lambda **kw: None
    r = box.call("review_booking", {"branch": "Gulshan", "date": d, "time": "21:00", "party_size": 8, "guest_name": "Peter", "phone": PHONE})
    assert "number" in r["error"] and "not the day or time" in r["error"]
