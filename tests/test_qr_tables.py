"""Ordering at the table: QR code, table PIN, one bill per table, a new PIN after the bill is paid (docs/QR_TABLES.md)."""
from datetime import timedelta

import pytest

from app import bills as bil, days as dys, orders as svc, reservations as rsv, table_access as tac
from tests.test_chat_api import api, llm  # noqa: F401  (fixtures: the customer API without a real AI)
from tests.test_dash import GULSHAN, PECHS, As, admin, place  # noqa: F401

DISH = "MENU001"


class Guest:
    """One phone at a table."""
    def __init__(self, client):
        self.c = client
        self.sid = client.post("/chat/session", json={}).json()["sid"]

    def __call__(self, method, path, **body):
        return self.c.request(method, f"/chat/{self.sid}{path}", json=body or None)

    def scan(self, access):
        return self("POST", "/table", code=access["code"])

    def order(self, qty=1, **details):
        self("POST", "/cart/add", menu_id=DISH, quantity=qty)
        r = self("POST", "/checkout/review", order_type="dine_in", name="Table guest", **details)
        if r.status_code != 200:
            return r
        return self("POST", "/checkout/place", token=r.json()["token"])


@pytest.fixture
def table5(db):
    rsv.ensure_tables(db)
    return tac.get(db, PECHS, 5)


def pay(db, order_nos):
    if not dys.current_day(db, PECHS):
        dys.start_day(db, branch=PECHS, opening_float=0, by="t")
    b = bil.create_bill(db, order_nos=order_nos)
    return bil.record_payment(db, b["bill_no"], method="cash", amount=b["balance"], received=b["balance"])


def test_scan_pin_order_and_order_more(api, db, table5):
    g = Guest(api)
    t = g.scan(table5).json()
    assert t["cart"]["branch"]["id"] == PECHS and t["table"]["label"] == "Table 5" and not t["table"]["verified"]
    r = g.order()
    assert r.status_code != 200 and "PIN" in r.json()["detail"] and not db["orders"].count_documents({})
    g("DELETE", "/cart")
    assert g("POST", "/table/pin", pin=table5["pin"]).json()["table"]["verified"]
    for _ in range(4):                                                      # more often than the limit for one phone
        assert g.order().status_code == 200
    t = g("GET", "/table").json()["table"]
    assert len(t["orders"]) == 4 and t["total_pkr"] == 4 * 420
    assert {o["table_no"] for o in db["orders"].find()} == {5}


def test_two_phones_see_the_same_table_and_get_one_bill(api, db, table5, admin):
    a, b = Guest(api), Guest(api)
    for g in (a, b):
        g.scan(table5)
        assert g.order(table_pin=table5["pin"]).status_code == 200           # the PIN can also be given at checkout
    assert a("GET", "/table").json()["table"]["total_pkr"] == 840
    ready = admin.get("bills").json()["ready"]
    assert len(ready) == 1 and ready[0]["tables"] == [5] and ready[0]["orders"] == 2
    assert admin.do("bill.create", order_nos=ready[0]["order_nos"]).status_code == 200
    assert admin.do("bill.create", branch=GULSHAN, order_nos=ready[0]["order_nos"]).status_code != 200


def test_paying_ends_the_visit(api, db, table5):
    g = Guest(api)
    g.scan(table5)
    first = g.order(table_pin=table5["pin"]).json()["order"]["order_no"]
    second = g.order().json()["order"]["order_no"]
    pay(db, [first])
    assert g("GET", "/table").json()["table"]["verified"]                    # a friend has not paid yet
    pay(db, [second])
    t = g("GET", "/table").json()["table"]
    assert not t["verified"] and t["ended"] and not t["orders"]
    assert tac.get(db, PECHS, 5)["pin"] != table5["pin"]
    assert g.order().status_code != 200 and g.order(table_pin=table5["pin"]).status_code != 200      # from home, later
    assert tac.get(db, PECHS, 5)["code"] == table5["code"]                   # the printed code stays


def test_a_reviewed_order_is_refused_after_a_new_pin(api, db, table5):
    g = Guest(api)
    g.scan(table5)
    g("POST", "/cart/add", menu_id=DISH, quantity=1)
    token = g("POST", "/checkout/review", order_type="dine_in", name="Ali", table_pin=table5["pin"]).json()["token"]
    tac.new_pin(db, PECHS, 5)
    assert g("POST", "/checkout/place", token=token).status_code == 409 and not db["orders"].count_documents({})


def test_without_scanning_the_pin_is_still_needed(api, db, table5):
    g = Guest(api)
    g("POST", "/cart/branch", branch="PECHS")
    assert "PIN" in g.order(table_no=5).json()["detail"]
    g("DELETE", "/cart")
    assert g.order(table_no=6, table_pin=table5["pin"]).status_code != 200   # the PIN of another table
    g("DELETE", "/cart")
    assert g.order(table_no=5, table_pin=table5["pin"]).status_code == 200
    g("DELETE", "/table")
    assert g("GET", "/table").json()["table"] is None
    assert place(db, order_type="dine_in", phone=None, table_no=7)           # staff need no PIN


def test_guessing_the_pin_is_stopped(db, table5):
    now = tac.now_pkt()
    wrong = "1234" if table5["pin"] != "1234" else "4321"
    for _ in range(tac.MAX_WRONG):
        with pytest.raises(tac.TableError, match="not right"):
            tac.check_pin(db, PECHS, 5, wrong, lambda: now)
    with pytest.raises(tac.TableError, match="Too many"):
        tac.check_pin(db, PECHS, 5, table5["pin"], lambda: now)
    assert tac.check_pin(db, PECHS, 6, tac.get(db, PECHS, 6)["pin"])         # only this table
    assert tac.check_pin(db, PECHS, 5, table5["pin"], lambda: now + timedelta(hours=2))
    assert tac.check_pin(db, PECHS, 5, tac.new_pin(db, PECHS, 5)["pin"], lambda: now)


def test_bad_codes(api, db, table5):
    g = Guest(api)
    assert g("POST", "/table", code="nosuchcode123").status_code == 404
    rsv.update_table(db, table5["_id"], active=False)
    assert g.scan(table5).status_code == 404


def test_waiter_and_bill(api, db, table5, admin):
    g, waiter = Guest(api), As(api, db, "waiter")
    memory = waiter.pulse()["memory"]
    g.scan(table5)
    assert g("POST", "/table/ask", kind="waiter").status_code == 403         # no PIN: nobody calls the waiter from home
    g("POST", "/table/pin", pin=table5["pin"])
    assert g("POST", "/table/ask", kind="bill").status_code == 409           # nothing ordered
    g.order()
    for kind in ("waiter", "bill", "bill"):
        assert g("POST", "/table/ask", kind=kind).status_code == 200
    assert set(g("GET", "/table").json()["table"]["asked"]) == {"waiter", "bill"}
    p = waiter.pulse(memory=memory)
    assert p["badges"]["floor"] == 2 and sum(e["kind"] == "table" for e in p["events"]) == 2
    assert not [e for e in waiter.pulse(memory=p["memory"])["events"] if e["kind"] == "table"]
    row = next(t for t in waiter.get("floor").json()["tables"] if t["no"] == 5)
    assert row["pin"] == table5["pin"] and row["state"] == "occupied" and len(row["asked"]) == 2
    assert waiter.do("table.done", id=row["asked"][0]["id"]).status_code == 200
    assert waiter.do("table.done", id=row["asked"][0]["id"]).status_code == 409
    assert As(api, db, "kitchen").get("floor").status_code == 403


def test_the_table_stays_occupied_until_paid(api, db, table5):
    g = Guest(api)
    g.scan(table5)
    no = g.order(table_pin=table5["pin"]).json()["order"]["order_no"]
    for s in (svc.CONFIRMED, svc.READY, svc.COMPLETED):
        svc.change_status(db, no, s)

    def state():
        return next(t for t in rsv.floor(db, PECHS) if t["table_no"] == 5)["state"]
    assert state() == "occupied"
    pay(db, [no])
    assert state() == "free"


def test_floor_buttons(api, db, table5, admin):
    r = admin.do("table.walk_in", party=2, tables=[5])
    assert table5["pin"] in r.json()["message"]
    res = db["reservations"].find_one()["_id"]
    assert admin.do("booking.status", reservation_no=res, status="COMPLETED").status_code == 200
    after = tac.get(db, PECHS, 5)
    assert after["pin"] != table5["pin"]
    assert admin.do("table.new_pin", table_no=5).status_code == 200 and tac.get(db, PECHS, 5)["pin"] != after["pin"]
    qr = admin.get("table-qr").json()["tables"]
    assert len(qr) == 18 and len({t["url"] for t in qr}) == 18 and table5["code"] in qr[4]["url"]


def test_the_ai_asks_for_the_pin(db, table5):
    from chatbot.tools import ToolBox
    box = ToolBox(db, session_id="x")
    box.cart.set_branch("PECHS")
    box.call("add_to_cart", {"menu_id": DISH})
    r = box.call("review_order", {"order_type": "dine_in", "customer_name": "Ali", "table_no": 5})
    assert "PIN" in r["error"]
    r = box.call("review_order", {"order_type": "dine_in", "customer_name": "Ali", "table_no": 5, "table_pin": table5["pin"]})
    assert r["review"]["table_no"] == 5 and table5["pin"] not in str(r)
    box.turn += 1
    assert box.call("place_order", {})["placed"]
