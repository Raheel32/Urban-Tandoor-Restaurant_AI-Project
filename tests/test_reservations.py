"""Tables and reservations (app/reservations.py) and the /tables, /reservations API. In-memory MongoDB, real branch data."""
from datetime import datetime, timedelta

import pytest

from app import config
from app import orders as order_svc
from app import reservations as rsv
from chatbot.clock import PKT, now_pkt

PECHS, GULSHAN = "UTG-KHI-001", "UTG-KHI-002"
T0 = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)


class Clock:
    """A clock the test can move forward."""
    def __init__(self, at=T0):
        self.at = at

    def __call__(self):
        return self.at

    def move(self, minutes):
        self.at += timedelta(minutes=minutes)


@pytest.fixture()
def clock():
    return Clock()


def book(db, clock, **changes):
    details = dict(branch="PECHS", date="2026-11-17", time="19:30", party_size=4, guest_name="Ali Khan", phone="0300 1234567")
    details.update(changes)
    return rsv.create_reservation(db, now_fn=clock, **details)


def only_tables(db, branch_id, keep):
    """Take every other table out of use, to make 'full' easy to reach."""
    for t in rsv.list_tables(db, branch_id):
        if t["table_no"] not in keep:
            rsv.update_table(db, t["table_id"], active=False)


# ------------------------------------------------------------------ tables
def test_tables_are_created_from_the_branch_data_once(db):
    pechs, gulshan = rsv.list_tables(db, PECHS), rsv.list_tables(db, GULSHAN)
    assert len(pechs) == 18 and {t["seats"] for t in pechs} == {4}
    assert len(gulshan) == 24 and sum(t["seats"] for t in gulshan) == 112 and [t["seats"] for t in gulshan][-8:] == [6] * 8
    rsv.update_table(db, rsv.table_id(PECHS, 1), seats=8, label="Window booth")
    assert rsv.ensure_tables(db) == 0                                         # never overwrites staff edits
    assert rsv.list_tables(db, PECHS)[0]["seats"] == 8 and rsv.list_tables(db, PECHS)[0]["label"] == "Window booth"


def test_plan_seats():
    assert rsv.plan_seats(3, 10) == [2, 4, 4] and rsv.plan_seats(0, 10) == [] and sum(rsv.plan_seats(5, 23)) == 23


def test_update_table_rules(db, clock):
    tid = rsv.table_id(PECHS, 1)
    with pytest.raises(rsv.ReservationError, match="1 to 30 seats"):
        rsv.update_table(db, tid, seats=40)
    with pytest.raises(rsv.ReservationError) as missing:
        rsv.update_table(db, "nope", seats=2)
    assert missing.value.status == 404
    book(db, clock)                                                           # takes table 1 tonight
    with pytest.raises(rsv.ReservationError, match="bookings coming up") as busy:
        rsv.update_table(db, tid, active=False, now_fn=clock)
    assert busy.value.status == 409


# ------------------------------------------------------------------ booking
def test_booking_picks_the_smallest_free_table_and_locks_its_time(db, clock):
    res = book(db, clock)
    assert res["reservation_no"] == "RES-2026-000001" and res["status"] == rsv.BOOKED
    assert res["table_nos"] == [1] and res["stay_minutes"] == 90 and res["guest"]["phone"] == "+923001234567"
    assert res["end"] == "2026-11-17T21:00:00+05:00" and res["hold_until"] == "2026-11-17T21:15:00+05:00"
    slots = sorted(s["slot"] for s in db.table_slots.find({"reservation_no": res["reservation_no"]}))
    assert slots[0] == "2026-11-17T19:30" and slots[-1] == "2026-11-17T21:00" and len(slots) == 7
    assert book(db, clock, party_size=2, phone="03001234568")["stay_minutes"] == 60
    assert "session_id" not in res and "client_key" not in res


def test_a_table_is_never_booked_twice(db, clock):
    only_tables(db, PECHS, keep={1})
    book(db, clock)
    with pytest.raises(rsv.ReservationError) as full:
        book(db, clock, time="20:00", phone="03001234568")                  # overlaps 19:30-21:15
    assert full.value.status == 409 and "21:30" in full.value.alternatives and "17:30" in full.value.alternatives
    assert book(db, clock, time="21:30", phone="03001234568")["table_nos"] == [1]   # right after the cleaning gap


def test_if_a_table_is_taken_between_checking_and_locking_another_is_chosen(db, clock, monkeypatch):
    first = book(db, clock)                                                   # table 1 is really taken
    real_busy, calls = rsv._busy, []

    def stale_busy(*args, **kwargs):                                          # the first check does not see it yet
        calls.append(1)
        return set() if len(calls) == 1 else real_busy(*args, **kwargs)
    monkeypatch.setattr(rsv, "_busy", stale_busy)
    second = book(db, clock, phone="03001234568")
    assert first["table_nos"] == [1] and second["table_nos"] == [2]
    assert db.table_slots.count_documents({"hold": {"$exists": True}, "reservation_no": {"$exists": False}}) == 0


def test_big_parties_get_neighbouring_tables_joined(db, clock):
    assert book(db, clock, party_size=10)["table_nos"] == [1, 2, 3]
    assert book(db, clock, party_size=7, phone="03001234568")["table_nos"] == [4, 5]
    assert book(db, clock, party_size=10, time="16:00", phone="03001234569")["stay_minutes"] == 120


@pytest.mark.parametrize("changes, message", [
    ({"time": "14:00"}, "already passed"),
    ({"time": "19:15"}, "every 30 minutes"),
    ({"time": "15:00"}, "at least 30 minutes ahead"),
    ({"date": "2026-12-30"}, "up to 30 days ahead"),
    ({"party_size": 13}, "more than 12 guests"),
    ({"party_size": 0}, "at least 1 guest"),
    ({"date": "17/11/2026"}, "YYYY-MM-DD"),
    ({"time": "evening"}, "like 19:30"),
    ({"branch": "Clifton"}, "Unknown branch"),
    ({"phone": None}, "mobile number is needed"),
    ({"phone": "12345"}, "does not look right"),
    ({"guest_name": "?"}, "guest's name"),
])
def test_bad_requests_are_refused_with_a_clear_message(db, clock, changes, message):
    with pytest.raises(rsv.ReservationError, match=message):
        book(db, clock, **changes)
    assert db.reservations.count_documents({}) == 0 and db.table_slots.count_documents({}) == 0


def test_staff_may_book_right_now_and_for_big_groups(db, clock):
    res = rsv.create_reservation(db, branch="PECHS", date="2026-11-17", time="15:00", party_size=13, guest_name="Office party",
                                 phone="03001234567", staff=True, now_fn=clock)
    assert res["table_nos"] == [1, 2, 3, 4] and res["stay_minutes"] == 120          # 4 x 4 seats joined


def test_time_formats():
    now = T0
    assert rsv.parse_when("today", "7:30 pm", now).strftime("%Y-%m-%d %H:%M") == "2026-11-17 19:30"
    assert rsv.parse_when("tomorrow", "8pm", now).strftime("%Y-%m-%d %H:%M") == "2026-11-18 20:00"
    assert rsv.parse_when("2026-11-20", "20:00", now).tzinfo is PKT


def test_same_client_key_returns_the_same_booking(db, clock):
    first = book(db, clock, client_key="chat:x")
    again = book(db, clock, client_key="chat:x")
    assert first["reservation_no"] == again["reservation_no"] and db.reservations.count_documents({}) == 1


# ------------------------------------------------------------------ no-shows
def test_late_bookings_become_no_shows_and_free_the_table(db, clock):
    res = book(db, clock, time="16:00")
    clock.move(74)                                                            # 16:14: still within the 15-minute grace
    assert rsv.expire_no_shows(db, clock) == []
    clock.move(2)                                                             # 16:16
    assert rsv.expire_no_shows(db, clock) == [res["reservation_no"]]
    after = rsv.get_reservation(db, res["reservation_no"])
    assert after["status"] == rsv.NO_SHOW and after["status_history"][-1]["by"] == "system"
    assert db.table_slots.count_documents({"reservation_no": res["reservation_no"]}) == 0


def test_guests_with_repeated_no_shows_must_call(db, clock):
    for time in ("16:00", "16:30"):
        book(db, clock, time=time)
    clock.move(120)
    rsv.expire_no_shows(db, clock)
    with pytest.raises(rsv.ReservationError, match="call the restaurant") as refused:
        book(db, clock, time="20:00")
    assert refused.value.status == 403
    staff = rsv.create_reservation(db, branch="PECHS", date="2026-11-17", time="20:00", party_size=4, guest_name="Ali Khan",
                                   phone="0300 1234567", staff=True, now_fn=clock)
    assert staff["status"] == rsv.BOOKED


# ------------------------------------------------------------------ seating, clearing, cancelling
def test_seat_early_on_time_and_clear_the_table(db, clock):
    res = book(db, clock)
    no = res["reservation_no"]
    clock.at = T0.replace(hour=18, minute=0)
    with pytest.raises(rsv.ReservationError, match="can be seated from 18:30"):
        rsv.change_status(db, no, rsv.SEATED, now_fn=clock)
    clock.at = T0.replace(hour=19, minute=0)                                  # 30 min early, table free: fine
    seated = rsv.change_status(db, no, rsv.SEATED, by="Sana", now_fn=clock)
    assert seated["status"] == rsv.SEATED and seated["seated_at"].endswith("19:00:00+05:00")
    assert db.table_slots.find_one({"_id": f"{PECHS}:T01|2026-11-17T19:00"})["reservation_no"] == no
    clock.at = T0.replace(hour=20, minute=0)
    done = rsv.change_status(db, no, rsv.COMPLETED, now_fn=clock)
    assert done["status"] == rsv.COMPLETED and done["ended_at"]
    assert not db.table_slots.find_one({"reservation_no": no, "slot": {"$gte": "2026-11-17T20:00"}})
    again = rsv.create_reservation(db, branch="PECHS", date="2026-11-17", time="20:00", party_size=4, guest_name="Next",
                                   phone="03001234568", staff=True, now_fn=clock)
    assert again["table_nos"] == [1]                                          # the rest of the slot is free again


def test_seating_early_is_refused_while_the_table_is_still_in_use(db, clock):
    only_tables(db, PECHS, keep={1})
    book(db, clock, time="17:00", party_size=2, phone="03001234568")          # 17:00-18:00 + gap -> 18:15
    late = book(db, clock, time="18:30")
    clock.at = T0.replace(hour=17, minute=45)
    with pytest.raises(rsv.ReservationError, match="still in use until 18:30"):
        rsv.change_status(db, late["reservation_no"], rsv.SEATED, now_fn=clock)
    assert db.table_slots.count_documents({"reservation_no": {"$exists": False}}) == 0


def test_cancel_needs_a_reason_frees_the_table_and_is_final(db, clock):
    res = book(db, clock)
    with pytest.raises(rsv.ReservationError, match="reason"):
        rsv.change_status(db, res["reservation_no"], rsv.CANCELLED, now_fn=clock)
    out = rsv.change_status(db, res["reservation_no"], rsv.CANCELLED, reason="Guest called", now_fn=clock)
    assert out["status"] == rsv.CANCELLED and db.table_slots.count_documents({}) == 0
    with pytest.raises(rsv.ReservationError) as final:
        rsv.change_status(db, res["reservation_no"], rsv.SEATED, now_fn=clock)
    assert final.value.status == 409


def test_guest_can_cancel_only_their_own_upcoming_booking(db, clock):
    mine = book(db, clock)
    with pytest.raises(rsv.ReservationError, match="made in this chat"):
        rsv.cancel_by_guest(db, mine["reservation_no"], ["RES-2026-000099"], now_fn=clock)
    assert rsv.cancel_by_guest(db, mine["reservation_no"].lower(), [mine["reservation_no"]], now_fn=clock)["status"] == rsv.CANCELLED


def test_a_change_is_refused_if_someone_else_changed_the_booking_meanwhile(db, clock, monkeypatch):
    no = book(db, clock, time="15:30")["reservation_no"]
    stale = db.reservations.find_one({"_id": no})
    rsv.change_status(db, no, rsv.CANCELLED, reason="first", now_fn=clock)
    real = db.reservations.find_one
    monkeypatch.setattr(db.reservations, "find_one", lambda q, *a, **k: dict(stale) if q == {"_id": no} else real(q, *a, **k))
    with pytest.raises(rsv.ReservationError, match="just changed by someone else"):
        rsv.change_status(db, no, rsv.NO_SHOW, now_fn=clock)


# ------------------------------------------------------------------ walk-ins, orders, floor
def test_walk_ins_avoid_tables_booked_soon_and_dine_in_orders_link_to_them(db, clock):
    only_tables(db, PECHS, keep={1, 2})
    book(db, clock, time="15:30")                                             # table 1 is needed at 15:30
    walk = rsv.seat_walk_in(db, branch="PECHS", party_size=2, now_fn=clock)
    assert walk["status"] == rsv.SEATED and walk["table_nos"] == [2] and walk["guest"]["name"] == "Walk-in guest"
    with pytest.raises(rsv.ReservationError, match="No table for 2 is free"):
        rsv.seat_walk_in(db, branch="PECHS", party_size=2, now_fn=clock)
    order = order_svc.create_order(db, branch="PECHS", order_type="dine_in", customer_name="Walk-in guest", table_no=2,
                                   items=[{"menu_id": "MENU001"}], now_fn=clock)
    assert order["reservation_no"] == walk["reservation_no"]
    assert rsv.get_reservation(db, walk["reservation_no"])["order_nos"] == [order["order_no"]]
    with pytest.raises(order_svc.OrderError, match="Table 5 is not in use"):
        order_svc.create_order(db, branch="PECHS", order_type="dine_in", customer_name="Guest", table_no=5,
                               items=[{"menu_id": "MENU001"}], now_fn=clock)


def test_floor_shows_free_reserved_occupied_and_not_in_use(db, clock):
    rsv.update_table(db, rsv.table_id(PECHS, 18), active=False)
    book(db, clock, time="15:30")                                             # table 1: reserved soon
    rsv.seat_walk_in(db, branch="PECHS", party_size=4, now_fn=clock)          # table 2: occupied
    order_svc.create_order(db, branch="PECHS", order_type="dine_in", customer_name="Guest", table_no=5,
                           items=[{"menu_id": "MENU001"}], now_fn=clock)      # table 5: occupied by an open order
    states = {t["table_no"]: t["state"] for t in rsv.floor(db, PECHS, now_fn=clock)}
    assert (states[1], states[2], states[5], states[18], states[3]) == ("reserved", "occupied", "occupied", "inactive", "free")


# ------------------------------------------------------------------ API
def _tomorrow():
    return (now_pkt() + timedelta(days=1)).date().isoformat()


BODY = {"branch": "PECHS", "time": "20:00", "party_size": 4, "guest_name": "Ali Khan", "phone": "03001234567"}


def test_api_tables_and_floor(client):
    tables = client.get("/tables", params={"branch_id": PECHS}).json()
    assert len(tables) == 18
    r = client.patch(f"/tables/{PECHS}:T03", json={"seats": 6, "area": "Terrace"})
    assert r.status_code == 200 and r.json()["seats"] == 6 and r.json()["area"] == "Terrace"
    assert client.patch(f"/tables/{PECHS}:T03", json={"seats": 99}).status_code == 422
    floor = client.get(f"/tables/floor/{PECHS}").json()
    assert len(floor) == 18 and {t["state"] for t in floor} <= {"free", "reserved", "occupied", "inactive"}


def test_api_book_check_walk_in_and_move(client):
    day = _tomorrow()
    check = client.get("/reservations/availability", params={"branch": "PECHS", "date": day, "time": "20:00", "party_size": 4})
    assert check.status_code == 200 and check.json()["available"] is True
    r = client.post("/reservations", json={**BODY, "date": day}, headers={"Idempotency-Key": "k1"})
    assert r.status_code == 201
    no = r.json()["reservation_no"]
    assert client.post("/reservations", json={**BODY, "date": day}, headers={"Idempotency-Key": "k1"}).json()["reservation_no"] == no
    assert [x["reservation_no"] for x in client.get("/reservations", params={"date": day}).json()] == [no]
    assert client.get(f"/reservations/{no}").json()["status"] == "BOOKED"
    assert client.post(f"/reservations/{no}/status", json={"status": "SEATED"}).status_code == 409       # tomorrow
    assert client.post(f"/reservations/{no}/status", json={"status": "CANCELLED"}).status_code == 422    # no reason
    assert client.post(f"/reservations/{no}/status", json={"status": "cancelled", "reason": "Guest called"}).json()["status"] == "CANCELLED"
    walk = client.post("/reservations/walk-in", json={"branch": "PECHS", "party_size": 3})
    assert walk.status_code == 201 and walk.json()["status"] == "SEATED"
    assert client.post("/reservations/expire-no-shows").json() == {"expired": []}
    assert client.get("/reservations/RES-2026-999999").status_code == 404


def test_api_full_time_returns_alternatives(client, db):
    for t in rsv.list_tables(db, PECHS)[1:]:
        rsv.update_table(db, t["table_id"], active=False)
    day = _tomorrow()
    assert client.post("/reservations", json={**BODY, "date": day}).status_code == 201
    r = client.post("/reservations", json={**BODY, "date": day, "phone": "03001234568"})
    assert r.status_code == 409 and "22:00" in r.json()["detail"]["alternatives"]   # 20:00 + 90 min + 15 min gap = 21:45


def test_api_staff_key(client, monkeypatch):
    monkeypatch.setattr(config, "STAFF_API_KEY", "s3cret")
    assert client.get("/tables", params={"branch_id": PECHS}).status_code == 401
    assert client.get("/reservations", headers={"X-Staff-Key": "s3cret"}).status_code == 200


# ------------------------------------------------------------------ staff table picker
@pytest.mark.parametrize("party, size, tables", [
    (2, 4, list(range(1, 17))), (4, 4, list(range(1, 17))),            # Gulshan: tables 1-16 have 4 seats
    (5, 6, list(range(17, 25))), (6, 6, list(range(17, 25))),          # tables 17-24 have 6 seats
])
def test_staff_see_only_free_tables_of_the_size_that_fits(db, clock, party, size, tables):
    opts = rsv.table_options(db, branch="Gulshan", party_size=party, date="2026-11-17", time="20:00", now_fn=clock)
    assert opts["size"] == size and opts["best_fit"] is True and opts["joined"] == []
    assert [t["table_no"] for t in opts["tables"]] == tables and {t["seats"] for t in opts["tables"]} == {size}


def test_picker_hides_taken_tables_and_falls_back_to_the_next_size(db, clock):
    for n in range(1, 17):                                                  # every 4-seat table at Gulshan booked 20:00
        rsv.create_reservation(db, branch="Gulshan", date="2026-11-17", time="20:00", party_size=4, guest_name="Guest",
                               phone=f"0300{n:07d}", table_nos=[n], staff=True, now_fn=clock)
    opts = rsv.table_options(db, branch="Gulshan", party_size=4, date="2026-11-17", time="20:00", now_fn=clock)
    assert opts["best_fit"] is False and opts["best_size"] == 4 and opts["size"] == 6
    assert [t["table_no"] for t in opts["tables"]] == list(range(17, 25))
    later = rsv.table_options(db, branch="Gulshan", party_size=4, date="2026-11-17", time="22:00", now_fn=clock)
    assert later["best_fit"] is True and len(later["tables"]) == 16       # free again after 21:30 + 15 min gap


def test_picker_offers_joined_tables_when_no_single_table_fits(db, clock):
    opts = rsv.table_options(db, branch="PECHS", party_size=10, date="2026-11-17", time="20:00", now_fn=clock)
    assert opts["tables"] == [] and opts["joined"][0] == {"table_nos": [1, 2, 3], "seats": 12}
    res = rsv.create_reservation(db, branch="PECHS", date="2026-11-17", time="20:00", party_size=10, guest_name="Team",
                                 phone="03001234567", table_nos=opts["joined"][1]["table_nos"], staff=True, now_fn=clock)
    assert res["table_nos"] == [2, 3, 4]


def test_picker_for_walk_ins_looks_at_right_now(db, clock):
    order_svc.create_order(db, branch="PECHS", order_type="dine_in", customer_name="Guest", table_no=1,
                           items=[{"menu_id": "MENU001"}], now_fn=clock)  # table 1 has an open order
    book(db, clock, time="15:30", phone="03001234568", table_nos=[2])     # table 2 is needed at 15:30
    opts = rsv.table_options(db, branch="PECHS", party_size=4, now_fn=clock)
    assert opts["when"] == "now" and [t["table_no"] for t in opts["tables"]][:2] == [3, 4]
    with pytest.raises(rsv.ReservationError, match="already passed"):
        rsv.table_options(db, branch="PECHS", party_size=4, date="2026-11-17", time="14:00", now_fn=clock)


def test_api_table_options(client):
    r = client.get("/tables/options", params={"branch": "Gulshan", "party_size": 6})
    assert r.status_code == 200 and r.json()["size"] == 6 and len(r.json()["tables"]) == 8
