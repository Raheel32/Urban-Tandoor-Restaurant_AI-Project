"""The website's own doors (app/routers/site.py): free times, booking and tracking an order."""
from datetime import timedelta

import pytest

from app import config, orders, reservations as res
from chatbot.clock import now_pkt

BRANCH = "UTG-KHI-001"
DAY = (now_pkt() + timedelta(days=3)).date().isoformat()


@pytest.fixture
def visitor(client, monkeypatch):
    """Behind Render: the visitor's address comes from X-Forwarded-For, so the limits work."""
    monkeypatch.setattr(config, "API_TRUST_PROXY", True)
    client.headers["X-Forwarded-For"] = "39.40.1.2"
    return client


@pytest.fixture
def client(db):
    from fastapi.testclient import TestClient
    from app.db import get_db
    from app.main import app
    res.ensure_tables(db)
    app.dependency_overrides[get_db] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.clear()


def form(**changes):
    return {"branch": BRANCH, "date": DAY, "time": "20:30", "guests": 4, "name": "Hamza Siddiqui", "phone": "0300 1234567",
            "key": "a1b2c3d4-0000-1111", **changes}


def order(db, **kw):
    return orders.create_order(db, branch="PECHS", order_type="delivery", customer_name="Ali Khan", phone="0300 1234567",
                               address="House 12, Block 6, PECHS", items=[{"menu_id": "MENU001", "quantity": 2}], **kw)


def test_free_times_agree_with_the_booking_rules(visitor, db):
    got = visitor.get("/site/tables", params={"branch": BRANCH, "date": DAY, "guests": 4}).json()
    assert "20:30" in got["times"] and got["max_party"] == 12
    assert visitor.post("/site/bookings", json=form()).status_code == 201
    n = 0
    while res.availability(db, branch=BRANCH, date=DAY, time="20:30", party_size=4)["available"]:
        res.create_reservation(db, staff=True, branch=BRANCH, date=DAY, time="20:30", party_size=4, guest_name="Full House",
                               phone=f"0301 55{n:05d}")
        n += 1
    times = visitor.get("/site/tables", params={"branch": BRANCH, "date": DAY, "guests": 4}).json()["times"]
    for t in ("17:00", "18:30", "19:00", "20:30", "22:00", "22:30", "23:30"):
        assert (t in times) == res.availability(db, branch=BRANCH, date=DAY, time=t, party_size=4)["available"], t
    assert "20:30" not in times


def test_free_times_follow_the_opening_hours_and_the_clock(visitor, db):
    from app import hours
    day = {"open": "18:00", "close": "23:00"}
    hours.set_week(db, BRANCH, always_open=False, week={d: day for d in hours.DAYS})
    times = visitor.get("/site/tables", params={"branch": BRANCH, "date": DAY, "guests": 4}).json()["times"]
    assert times[0] == "18:00" and times[-1] == "21:30"              # 90 minutes, free again by 23:00
    yesterday = (now_pkt() - timedelta(days=1)).date().isoformat()
    assert visitor.get("/site/tables", params={"branch": BRANCH, "date": yesterday, "guests": 2}).json()["times"] == []


def test_booking_is_saved_once_and_shown_to_staff(visitor, db):
    first = visitor.post("/site/bookings", json=form())
    again = visitor.post("/site/bookings", json=form())
    assert first.status_code == again.status_code == 201 and first.json() == again.json()
    b = first.json()
    assert b["time"] == "20:30" and b["please_arrive_by"] == "20:45" and "1234567" not in b["phone"]
    saved = res.list_reservations(db, branch_id=BRANCH, date=DAY)
    assert [(r["source"], r["guest"]["name"]) for r in saved] == [("website", "Hamza Siddiqui")]


def test_booking_mistakes_and_limits(visitor, db, monkeypatch):
    assert "phone number" in visitor.post("/site/bookings", json=form(phone="12345")).json()["detail"]
    assert visitor.post("/site/bookings", json=form(guests=30)).status_code == 422
    monkeypatch.setattr(config, "SITE_BOOKINGS_PER_IP_DAY", 1)
    assert visitor.post("/site/bookings", json=form()).status_code == 201
    r = visitor.post("/site/bookings", json=form(phone="0321 7654321", key="another-key-000001"))
    assert r.status_code == 429 and "Too many bookings" in r.json()["detail"]
    monkeypatch.setattr(config, "RESERVATIONS_ENABLED", False)
    assert visitor.get("/site/tables", params={"branch": BRANCH, "date": DAY, "guests": 2}).status_code == 403


def test_tracking_needs_number_and_phone_and_hides_personal_details(visitor, db):
    no = order(db)["order_no"]
    for typed in (no, no.lower(), str(int(no[-6:])), f"#{no[-4:]}"):
        r = visitor.post("/site/track", json={"order_no": typed, "phone": "0300-1234567"})
        assert r.status_code == 200 and r.json()["order_no"] == no, typed
    v = r.json()
    assert v["steps"][0]["state"] == "current" and v["lines"][0]["item"] == "Chicken Biryani" and v["total_pkr"] >= 840
    assert not any(word in r.text for word in ("Ali Khan", "House 12", "1234567", "4567"))
    wrong = visitor.post("/site/track", json={"order_no": no, "phone": "0321 7654321"})
    missing = visitor.post("/site/track", json={"order_no": "999", "phone": "0300 1234567"})
    assert wrong.status_code == missing.status_code == 404 and wrong.json() == missing.json()   # does not say which was wrong


def test_old_orders_cannot_be_tracked(visitor, db):
    no = order(db)["order_no"]
    db.orders.update_one({"_id": no}, {"$set": {"created_at": (now_pkt() - timedelta(days=3)).isoformat(timespec="seconds")}})
    assert visitor.post("/site/track", json={"order_no": no, "phone": "0300 1234567"}).status_code == 404


def test_guessing_is_stopped_but_watching_is_not(visitor, db, monkeypatch):
    monkeypatch.setattr(config, "SITE_TRACK_TRIES_PER_IP_HOUR", 3)
    no = order(db)["order_no"]
    good = {"order_no": no, "phone": "0300 1234567"}
    assert all(visitor.post("/site/track", json=good).status_code == 200 for _ in range(6))      # the page asks again and again
    for _ in range(3):
        assert visitor.post("/site/track", json={**good, "order_no": "555"}).status_code == 404
    assert visitor.post("/site/track", json=good).status_code == 429                             # not even the right answer now


def test_only_a_confirmed_vegetarian_dish_gets_the_veg_label(visitor, db):
    def veg(name):
        return next(i["veg"] for s in visitor.get("/chat/menu").json()["sections"] for i in s["items"] if i["name"] == name)
    assert veg("Zinger Burger") is False and veg("Daal Makhani") is False       # the data only says "candidate, verify recipe"
    db.menu_items.update_one({"item_name": "Daal Makhani"}, {"$set": {"dietary_hint": "Vegetarian"}})
    from chatbot.cards import _veg
    assert _veg(db.menu_items.find_one({"item_name": "Daal Makhani"})) is True
