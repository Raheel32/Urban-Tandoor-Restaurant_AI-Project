"""The guests' table map, and tables with unpaid QR orders that must not be promised to a booking (docs/RESERVATIONS.md)."""
from datetime import timedelta

import pytest

from app import orders as svc, reservations as rsv, table_access as tac
from tests.test_chat_api import api, llm, new_chat, register  # noqa: F401
from tests.test_dash import GULSHAN, PECHS, place  # noqa: F401

GUEST = {"guest_name": "Ali Khan", "phone": "0300 1234567"}


@pytest.fixture
def now(db):
    rsv.ensure_tables(db)
    return rsv.now_pkt()


def when(now, minutes):
    """The next possible start at least `minutes` ahead."""
    t = now + timedelta(minutes=minutes)
    t += timedelta(minutes=(-t.minute) % 30)
    return {"date": t.date().isoformat(), "time": t.strftime("%H:%M")}


def states(db, party=4, branch=PECHS, **w):
    return {t["table_no"]: t["state"] for t in rsv.table_map(db, branch=branch, party_size=party, **w)["tables"]}


# ---------------------------------------------------------------- the fix
def test_a_table_with_qr_guests_is_not_promised_soon(db, now):
    no = place(db, order_type="dine_in", phone=None, table_no=5)
    soon, later = when(now, 40), when(now, 200)
    assert states(db, **soon)[5] == "taken" and states(db, **later)[5] == "free"
    with pytest.raises(rsv.ReservationError, match="not free"):
        rsv.create_reservation(db, staff=True, branch=PECHS, party_size=4, table_nos=[5], **soon, **GUEST)
    for s in (svc.CONFIRMED, svc.READY, svc.COMPLETED):
        svc.change_status(db, no, s)
    assert states(db, **soon)[5] == "taken"                                   # they have eaten, but not paid
    db["orders"].update_one({"_id": no}, {"$set": {"payment.status": "paid"}})
    assert states(db, **soon)[5] == "free"


def test_new_pin_and_forgotten_orders_free_the_table(db, now):
    a, b = (place(db, order_type="dine_in", phone=None, table_no=n) for n in (5, 6))
    soon = when(now, 40)
    db["orders"].update_one({"_id": b}, {"$set": {"created_at": rsv.iso(now - timedelta(hours=7))}})
    assert states(db, **soon)[5] == "taken" and states(db, **soon)[6] == "free"
    svc.change_status(db, a, svc.CANCELLED, reason="left")
    assert states(db, **soon)[5] == "free"


def test_a_full_house_offers_later_times_only(db, now):
    for n in range(1, 19):
        db["orders"].insert_one({"_id": f"X{n}", "branch_id": PECHS, "order_type": "dine_in", "status": "READY", "table_no": n,
                                 "created_at": rsv.iso(now), "lines": [], "total_pkr": 1})
    soon = when(now, 40)
    a = rsv.availability(db, branch=PECHS, party_size=2, **soon)
    assert not a["available"]
    assert soon["time"] not in rsv.free_times(db, branch=PECHS, date=soon["date"], party_size=2)["times"]
    assert rsv.availability(db, branch=GULSHAN, party_size=2, **soon)["available"]


# ---------------------------------------------------------------- the map
def test_the_map_offers_the_right_size(db, now):
    w = when(now, 300)
    s = states(db, party=2, branch=GULSHAN, **w)                              # 16 tables of 4, 8 of 6
    assert s[1] == "free" and s[17] == "bigger"
    s = states(db, party=5, branch=GULSHAN, **w)
    assert s[1] == "small" and s[17] == "free"
    m = rsv.table_map(db, branch=GULSHAN, party_size=10, **w)
    assert m["joined"] and m["available"] and "free" not in {t["state"] for t in m["tables"]}


def test_book_a_chosen_table_on_the_website(client, db, now):
    w = when(now, 300)
    form = {"branch": PECHS, **w, "guests": 4, "table_no": 7, "name": "Ali Khan", "phone": "0300 1234567", "key": "k" * 20}
    r = client.post("/site/bookings", json=form)
    assert r.status_code == 201 and r.json()["tables"] == "Table 7"
    q = {"branch": PECHS, **w, "guests": 4}
    m = client.get("/site/table-map", params=q).json()
    assert next(t for t in m["tables"] if t["table_no"] == 7)["state"] == "taken"
    assert "Ali" not in str(m) and "RES-" not in str(m)
    r = client.post("/site/bookings", json={**form, "phone": "0321 7654321", "key": "j" * 20})
    assert r.status_code == 409 and "choose another" in r.json()["detail"]
    r = client.post("/site/bookings", json={**form, "phone": "0321 7654321", "key": "j" * 20, "table_no": None})
    assert r.status_code == 201 and r.json()["tables"] != "Table 7"
    assert client.get("/site/table-map", params={**q, "date": "2020-01-01"}).status_code != 200


def test_a_guest_cannot_take_a_table_that_is_not_offered(client, db, now):
    form = {"branch": GULSHAN, **when(now, 300), "guests": 2, "name": "Ali Khan", "phone": "0300 1234567", "key": "k" * 20}
    for n in (17, 99):
        assert client.post("/site/bookings", json={**form, "table_no": n}).status_code == 409


def test_book_in_the_app(api, db, now):
    w = when(now, 300)
    head = register(api)
    sid = new_chat(api, head)["sid"]
    form = {"branch": PECHS, **w, "guests": 2, "table_no": 3, "key": "k" * 20}
    r = api.post(f"/chat/{sid}/booking", json=form, headers=head)               # logged in: name and number are known
    assert r.status_code == 201 and r.json()["booking"]["tables"] == "Table 3"
    no = r.json()["booking"]["reservation_no"]
    assert r.json()["bookings"] == [no]
    assert api.post(f"/chat/{sid}/booking", json=form, headers=head).json()["booking"]["reservation_no"] == no      # pressed twice
    assert db["reservations"].count_documents({}) == 1
    guest = new_chat(api)["sid"]
    assert api.post(f"/chat/{guest}/booking", json={**form, "key": "j" * 20, "table_no": 4}).status_code == 422     # no name
    from app import live
    memory = {**live.new_memory(PECHS), "bookings": set(), "since": "2000"}
    assert [e["kind"] for e in live.check(db, memory, watch="", bookings=True)] == ["booking"]
