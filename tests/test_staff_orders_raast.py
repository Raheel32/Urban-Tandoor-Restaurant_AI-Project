"""Orders staff take themselves, safe cancelling, and the Raast payment QR (docs/STAFF_ORDERS.md, docs/RAAST.md)."""
from datetime import datetime

import pytest

from app import bills as bil, config, days, orders as svc, raast, riders as rdr, table_access as tac
from app import reservations as rsv
from chatbot.clock import now_pkt
from tests.test_dash import PECHS, As, admin, place     # noqa: F401

IBAN = "PK36SCBL0000001123456702"          # the example number of the IBAN standard; nobody's account
BIRYANI = {"menu_id": "MENU001", "quantity": 2}
HOME = {"name": "Ali Khan", "phone": "0300 1234567", "address": "House 4, Block 2, PECHS, Karachi"}


@pytest.fixture
def open_day(db, admin):
    admin.do("day.start", opening_float=5000)
    rsv.ensure_tables(db)
    return db


def stock(db):
    return {r["_id"]: (round(r["available"], 3), round(r["reserved"], 3), round(r["on_hand"], 3))
            for r in db["branch_stock"].find({"branch_id": PECHS})}


def new(who, **body):
    body = {"type": "takeaway", "items": [BIRYANI], "key": "k1", **body}
    return who.client.post(f"/dash/{PECHS}/do/order.new", json=body, headers=who.h)


# ---------------------------------------------------------------- making orders
def test_takeaway_needs_no_name_and_goes_straight_to_the_kitchen(client, db, admin, open_day):
    cashier = As(client, db, "cashier")
    r = new(cashier)
    assert r.status_code == 200, r.text
    o = svc.get_order(db, r.json()["order_no"])
    assert (o["status"], o["order_type"], o["walk_in"], o["source"]) == (svc.CONFIRMED, "pickup", True, "staff")
    assert o["customer"]["name"] == svc.WALK_IN and o["customer"]["phone"] is None
    assert new(cashier).json()["order_no"] == o["order_no"]                       # pressed twice: the same order
    assert db["orders"].count_documents({}) == 1
    assert cashier.get("board").json()["cooking"][0]["walk_in"] is True


def test_pay_at_once_makes_the_bill(client, db, admin, open_day):
    r = new(As(client, db, "cashier"), pay=True).json()
    assert bil.get_bill(db, r["bill_no"])["order_nos"] == [r["order_no"]]


def test_phone_orders_need_their_details(client, db, admin, open_day):
    cashier = As(client, db, "cashier")
    assert new(cashier, type="pickup", name="Ali Khan").status_code >= 400                  # no phone number
    assert new(cashier, type="delivery", name="Ali Khan", phone="0300 1234567").status_code >= 400       # no address
    ok = new(cashier, type="delivery", **HOME, landmark="Tariq Road", key="d")
    assert ok.status_code == 200, ok.text
    found = cashier.get("order-customer", phone="03001234567").json()
    assert (found["found"], found["name"], found["landmark"]) == (True, "Ali Khan", "Tariq Road")
    assert cashier.get("order-customer", phone="0311 1111111").json()["found"] is False


def test_table_order_joins_the_table(client, db, admin, open_day):
    r = new(As(client, db, "waiter"), type="dine_in", table_no=3, name="Table 3")
    assert r.status_code == 200, r.text
    assert svc.get_order(db, r.json()["order_no"])["table_no"] == 3


def test_before_the_day_starts_it_waits(client, db, admin, monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_OPEN_DAY", True)
    r = new(admin).json()
    assert svc.get_order(db, r["order_no"])["status"] == svc.PENDING and "waits" in r["message"]


def test_who_may_make_orders(client, db, admin, open_day):
    assert new(As(client, db, "kitchen")).status_code == 403
    form = As(client, db, "cashier").get("order-form").json()
    dish = next(d for c in form["categories"] for d in c["dishes"] if d["id"] == "MENU001")
    assert dish["can"] and dish["price"] > 0
    assert As(client, db, "host").get("order-form").status_code == 403


# ---------------------------------------------------------------- the guest cancels
def test_cancel_before_cooking_gives_the_stock_back(client, db, admin, open_day):
    before, cashier = stock(db), As(client, db, "cashier")
    no = new(cashier).json()["order_no"]
    assert stock(db) != before
    assert cashier.do("order.status", order_no=no, status="CANCELLED").status_code >= 400    # a reason is needed
    assert cashier.do("order.status", order_no=no, status="CANCELLED", reason="Guest had an emergency").status_code == 200
    assert stock(db) == before


def test_cancel_after_cooking_is_wastage(client, db, admin, open_day):
    before, cashier = stock(db), As(client, db, "cashier")
    no = new(cashier).json()["order_no"]
    svc.change_status(db, no, svc.READY)
    body = {"order_no": no, "status": "CANCELLED", "reason": "Guest had an emergency"}
    assert cashier.do("order.status", **body).status_code == 403                       # cooked: a manager decides
    assert admin.do("order.status", **body).status_code == 200
    now = stock(db)
    used = [k for k in before if now[k] != before[k]]
    assert used and all(now[k][1] == before[k][1] and now[k][2] < before[k][2] for k in used)
    wasted = list(db["stock_movements"].find({"movement_type": "WASTAGE", "reason": "Cancelled after cooking"}))
    assert len(wasted) == len(used)


def test_a_billed_order_needs_its_bill_void_first(client, db, admin, open_day):
    cashier = As(client, db, "cashier")
    r = new(cashier, pay=True).json()
    body = {"order_no": r["order_no"], "status": "CANCELLED", "reason": "Guest had an emergency"}
    assert cashier.do("bill.pay", bill_no=r["bill_no"], method="cash").status_code == 200
    refused = cashier.do("order.status", **body)
    assert refused.status_code == 409 and r["bill_no"] in refused.json()["detail"]
    void = admin.do("bill.void", bill_no=r["bill_no"], reason="Guest left", detail="emergency")
    assert void.status_code == 200, void.text
    done = cashier.do("order.status", **body)
    assert done.status_code == 200, done.text
    assert days.day_totals(db, days.current_day(db, PECHS))["net_sales"] == 0


def test_a_cashier_cannot_cancel_an_order_from_the_app(client, db, admin, open_day):
    no = place(db)
    svc.change_status(db, no, svc.CONFIRMED)
    db["orders"].update_one({"_id": no}, {"$set": {"source": "app"}})
    r = As(client, db, "cashier").do("order.status", order_no=no, status="CANCELLED", reason="Other reason")
    assert r.status_code == 403


# ---------------------------------------------------------------- the code
def test_typing_mistakes_in_the_iban_are_found():
    assert raast.clean_iban("pk36 scbl 0000 0011 2345 6702") == IBAN
    for bad in ("PK36SCBL0000001123456703", "PK36SCBL000000112345670", "GB29NWBK60161331926819", "", "0300 1234567"):
        with pytest.raises(raast.RaastError):
            raast.clean_iban(bad)


def test_the_code_has_the_published_layout():
    text = raast.payload(IBAN, 1290, datetime(2026, 12, 31, 23, 59))
    assert text[:-4] == "000202010212020200" + "0424" + IBAN + "05041290" + "0712311220262359" + "1004"
    assert text[-4:] == raast._crc(text[:-4]) and raast._crc("123456789") == "29B1"       # the check value of CRC-16/CCITT-FALSE


def on(db):
    raast.save(db, PECHS, on=True, iban=IBAN, title="Urban Tandoor", by="Asif")


def test_only_the_admin_changes_the_account(client, db, admin):
    assert As(client, db, "manager").do("raast.save", on=True, iban=IBAN, title="Mine").status_code == 403
    assert admin.do("raast.save", on=True, iban=IBAN, title="").status_code >= 400
    assert admin.do("raast.save", on=True, iban=IBAN, title="Urban Tandoor").status_code == 200
    shown = admin.get("payments")
    assert shown.json()["account"].endswith("6702") and IBAN not in shown.text                  # only a part of it on the screen
    assert admin.do("raast.save", on=False, iban="", title="").status_code == 200
    assert raast.get(db, PECHS)["iban"] == IBAN                                     # kept for the next time
    log = list(db["activity_log"].find({"action": "raast.settings"}))
    assert len(log) == 2 and all(x["by"] for x in log)                             # every change says who made it


def test_the_bill_shows_the_code_until_it_is_paid(client, db, admin, open_day):
    r = new(admin, pay=True).json()
    show = lambda: admin.do("bill.print", bill_no=r["bill_no"]).json()["print"]["html"]          # noqa: E731
    assert "Scan to pay" not in show()                                             # switched off
    on(db)
    total = bil.get_bill(db, r["bill_no"])["total"]
    html = show()
    assert f"Scan to pay PKR {total:,}" in html and "data:image/svg+xml" in html
    admin.do("bill.pay", bill_no=r["bill_no"], method="cash", amount=100)
    assert raast.for_bill(db, bil.get_bill(db, r["bill_no"]))["amount"] == total - 100
    assert admin.get("raast", amount=250).json()["code"]["amount"] == 250
    admin.do("bill.pay", bill_no=r["bill_no"], method="online", reference="1234")
    assert "Scan to pay" not in show()


def test_the_rider_shows_the_code_and_staff_confirm_the_money(client, db, admin, open_day):
    on(db)
    rdr.add(db, name="Kashif", phone="03009998877", pin="5791", branch_ids=[PECHS])
    doc = db["riders"].find_one({})
    no = new(admin, type="delivery", **HOME).json()["order_no"]
    svc.change_status(db, no, svc.READY)
    rdr.assign(db, no, doc["_id"], by="Asif")
    assert "raast" not in rdr.board(db, doc)["mine"][0]
    svc.change_status(db, no, svc.OUT_FOR_DELIVERY)
    mine = rdr.board(db, doc)["mine"][0]
    assert mine["raast"]["amount"] == mine["due_pkr"] > 0
    rdr.deliver(db, doc, no, "online")
    assert rdr.board(db, doc)["cash_pkr"] == 0                                       # nothing to hand in
    assert rdr.outstanding(db, PECHS)[0]["cards"][0]["online"] is True
    bill = lambda: bil.get_bill(db, svc.get_order(db, no)["bill_no"])                            # noqa: E731
    r = admin.do("rider.card", order_no=no, reference="TX1")
    assert r.status_code == 200, r.text
    assert bill()["status"] == bil.PAID and bill()["payments"][0]["method"] == "online"


def test_guests_at_the_table_see_the_code_after_the_bill_is_made(client, db, admin, open_day):
    on(db)
    no = new(admin, type="dine_in", table_no=3, name="Table 3").json()["order_no"]
    access = lambda: tac.get(db, PECHS, 3, now_pkt)                                              # noqa: E731
    visit = access()["visit"]
    assert tac.to_pay(db, visit) == []                                             # no bill yet: the amount can change
    with pytest.raises(tac.TableError):
        tac.ask(db, access(), "paid")
    bill = admin.do("bill.create", order_no=no).json()["bill_no"]
    assert [p["bill_no"] for p in tac.to_pay(db, visit)] == [bill]
    tac.ask(db, access(), "paid")
    assert [x["kind"] for x in tac.open_requests(db, PECHS)] == ["paid"]
    assert bil.get_bill(db, bill)["status"] == bil.UNPAID                          # saying it is not proof
    admin.do("bill.pay", bill_no=bill, method="online")
    assert tac.to_pay(db, visit) == []


def test_a_paid_bill_has_no_code(db):
    on(db)
    assert raast.for_bill(db, {"status": "PAID", "branch_id": PECHS, "balance": 0}) is None
