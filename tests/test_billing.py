"""Bills, payments, discounts, splits, voids (app/bills.py), Day Close (app/days.py), the /bills and /days API and the staff screens."""
from datetime import datetime
from pathlib import Path

import pytest

from app import bills as bil
from app import config
from app import days as dys
from app import orders as svc
from app import reservations as rsv
from app.money import split_equal
from chatbot.clock import PKT

ROOT = Path(__file__).resolve().parents[1]
PECHS = "UTG-KHI-001"
T0 = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)


def now():
    return T0


def order(db, **changes):
    details = dict(branch="PECHS", order_type="pickup", customer_name="Ali Khan", phone="0300 1234567",
                   items=[{"menu_id": "MENU001", "quantity": 2}])                  # 2 x 420 = 840
    details.update(changes)
    return svc.create_order(db, now_fn=now, **details)


@pytest.fixture()
def day(db):
    return dys.start_day(db, branch="PECHS", opening_float=5000, by="Sana", now_fn=now)


def bill_for(db, **changes):
    return bil.create_bill(db, order_nos=[order(db, **changes)["order_no"]], now_fn=now)


# ------------------------------------------------------------------ money helpers
def test_split_equal_always_adds_up():
    assert split_equal(1000, 3) == [333, 333, 334]
    assert [float(x) for x in split_equal("37.50", 7)] == [5.35] * 6 + [5.40]
    assert sum(split_equal("999.99", 4)) == split_equal("999.99", 1)[0]


# ------------------------------------------------------------------ making bills
def test_a_bill_copies_the_orders_and_an_order_can_be_billed_only_once(db):
    o = order(db)
    b = bil.create_bill(db, order_nos=[o["order_no"]], by="Sana", now_fn=now)
    assert b["bill_no"] == "BILL-2026-000001" and b["status"] == bil.UNPAID
    assert (b["subtotal"], b["tax"], b["total"], b["paid"], b["balance"]) == (840, 0, 840, 0, 840)
    assert b["lines"][0]["order_no"] == o["order_no"] and b["customer"] == "Ali Khan"
    assert db.orders.find_one({"_id": o["order_no"]})["bill_no"] == b["bill_no"]
    with pytest.raises(bil.BillError, match="already on bill") as again:
        bil.create_bill(db, order_nos=[o["order_no"]], now_fn=now)
    assert again.value.status == 409
    assert [x["order_no"] for x in bil.unbilled_orders(db, PECHS)] == []


def test_rejected_unknown_and_mixed_branch_orders_cannot_be_billed(db):
    rejected = order(db)
    svc.change_status(db, rejected["order_no"], svc.REJECTED, reason="busy", now_fn=now)
    with pytest.raises(bil.BillError, match="rejected"):
        bil.create_bill(db, order_nos=[rejected["order_no"]], now_fn=now)
    with pytest.raises(bil.BillError, match="not found"):
        bil.create_bill(db, order_nos=["ORD-2026-999999"], now_fn=now)
    other = order(db, branch="Gulshan")
    with pytest.raises(bil.BillError, match="same branch"):
        bil.create_bill(db, order_nos=[order(db)["order_no"], other["order_no"]], now_fn=now)
    with pytest.raises(bil.BillError, match="at least one order"):
        bil.create_bill(db, order_nos=[], now_fn=now)


def test_one_bill_for_a_whole_table(db):
    walk = rsv.seat_walk_in(db, branch="PECHS", party_size=4, now_fn=now)
    table = walk["table_nos"][0]
    first = order(db, order_type="dine_in", phone=None, table_no=table)
    second = order(db, order_type="dine_in", phone=None, table_no=table, items=[{"menu_id": "MENU001"}])
    b = bil.create_bill(db, reservation_no=walk["reservation_no"], now_fn=now)
    assert b["order_nos"] == [first["order_no"], second["order_no"]] and b["total"] == 1260 and b["table_nos"] == [table]
    with pytest.raises(bil.BillError, match="no orders left"):
        bil.create_bill(db, reservation_no=walk["reservation_no"], now_fn=now)


def test_delivery_fee_and_tax_are_added_when_configured(db, monkeypatch):
    zoned = bill_for(db, order_type="delivery", address="House 12, Street 4, Block 6, PECHS")
    assert zoned["delivery_fee"] == 100 and zoned["total"] == 940          # the PECHS sample area (app/delivery.py)
    db["delivery_zones"].delete_many({})                                    # no areas: the .env settings decide
    no_fee = bill_for(db, order_type="delivery", address="House 12, Street 4, Block 6, PECHS")
    assert no_fee["delivery_fee"] == 0 and "not set up" in no_fee["delivery_fee_note"]
    monkeypatch.setattr(config, "DELIVERY_FEE_PKR", 150.0)
    monkeypatch.setattr(config, "TAX_PERCENT", 16.0)
    b = bill_for(db, order_type="delivery", address="House 12, Street 4, Block 6, PECHS")
    assert (b["subtotal"], b["tax"], b["delivery_fee"], b["total"]) == (840, 134.4, 150, 1124.4)
    assert "Sales tax 16%" in bil.receipt_text(b)


# ------------------------------------------------------------------ discounts
def test_discount_needs_a_reason_and_an_approver_and_is_capped(db, monkeypatch):
    no = bill_for(db)["bill_no"]
    with pytest.raises(bil.BillError, match="reason"):
        bil.apply_discount(db, no, kind="percent", value=10, approved_by="Asif")
    with pytest.raises(bil.BillError, match="approving manager") as no_approver:
        bil.apply_discount(db, no, kind="percent", value=10, reason="Regular guest")
    assert no_approver.value.status == 403
    with pytest.raises(bil.BillError, match="above 50%"):
        bil.apply_discount(db, no, kind="percent", value=60, reason="Regular guest", approved_by="Asif")
    b = bil.apply_discount(db, no, kind="percent", value=10, reason="Regular guest", approved_by="Asif", now_fn=now)
    assert b["discount"]["amount"] == 84 and b["total"] == 756 and b["discount"]["approved_by"] == "Asif"
    b = bil.apply_discount(db, no, kind="amount", value=100, reason="Complaint", approved_by="Asif", now_fn=now)
    assert b["total"] == 740
    assert bil.apply_discount(db, no, kind="none", now_fn=now)["total"] == 840
    monkeypatch.setattr(config, "MANAGER_CODE", "4321")
    with pytest.raises(bil.BillError, match="manager code"):
        bil.apply_discount(db, no, kind="amount", value=50, reason="Complaint", approved_by="Asif", manager_code="0000")
    assert bil.apply_discount(db, no, kind="amount", value=50, reason="Complaint", approved_by="Asif",
                              manager_code="4321")["total"] == 790


def test_discount_is_locked_after_the_first_payment(db, day):
    no = bill_for(db)["bill_no"]
    bil.record_payment(db, no, method="card", amount=100, now_fn=now)
    with pytest.raises(bil.BillError, match="before the first payment"):
        bil.apply_discount(db, no, kind="percent", value=10, reason="Regular guest", approved_by="Asif")


# ------------------------------------------------------------------ payments
def test_payments_need_an_open_day(db):
    no = bill_for(db)["bill_no"]
    with pytest.raises(dys.DayError, match="Start Day first"):
        bil.record_payment(db, no, method="cash", now_fn=now)


def test_cash_with_tip_and_change_then_card_for_the_rest(db, day):
    o = order(db)
    no = bil.create_bill(db, order_nos=[o["order_no"]], now_fn=now)["bill_no"]
    b = bil.record_payment(db, no, method="cash", amount=400, tip=50, received=500, by="Sana", now_fn=now)
    p = b["payments"][0]
    assert b["status"] == bil.PARTIALLY_PAID and b["balance"] == 440 and (p["change"], p["tip"], p["day_no"]) == (50, 50, day["day_no"])
    assert db.orders.find_one({"_id": o["order_no"]})["payment"]["status"] == "unpaid"
    b = bil.record_payment(db, no, method="card", reference="slip 1234", now_fn=now)
    assert b["status"] == bil.PAID and b["balance"] == 0 and b["paid"] == 840 and b["tips"] == 50
    paid = db.orders.find_one({"_id": o["order_no"]})["payment"]
    assert paid["status"] == "paid" and paid["paid_with"] == "Card, Cash" and svc.customer_view(svc.get_order(db, o["order_no"]))["paid"]
    with pytest.raises(bil.BillError, match="paid; no more payments"):
        bil.record_payment(db, no, method="cash", now_fn=now)


@pytest.mark.parametrize("kwargs, message", [
    ({"method": "cheque"}, "Payment method must be"),
    ({"method": "cash", "amount": 900}, "Only PKR 840 is left"),
    ({"method": "cash", "amount": 840, "received": 800}, "less than the payment"),
    ({"method": "card", "tip": -5}, "cannot be negative"),
])
def test_bad_payments_are_refused(db, day, kwargs, message):
    no = bill_for(db)["bill_no"]
    with pytest.raises(bil.BillError, match=message):
        bil.record_payment(db, no, now_fn=now, **kwargs)
    assert bil.get_bill(db, no)["payments"] == []


def test_split_equally_between_three_people_pays_the_bill_exactly(db, day):
    no = bill_for(db, items=[{"menu_id": "MENU001", "quantity": 1}, {"menu_id": "MENU002"}])["bill_no"]
    total = bil.get_bill(db, no)["total"]
    shares = bil.split(db, no, 3)
    assert sum(shares) == pytest.approx(total)
    for method, share in zip(("cash", "card", "online"), shares):
        b = bil.record_payment(db, no, method=method, amount=share, now_fn=now)
    assert b["status"] == bil.PAID and b["balance"] == 0 and len(b["payments"]) == 3


def test_a_stale_bill_cannot_be_paid_twice(db, day, monkeypatch):
    no = bill_for(db)["bill_no"]
    stale = db.bills.find_one({"_id": no})
    bil.record_payment(db, no, method="card", now_fn=now)
    real = db.bills.find_one
    monkeypatch.setattr(db.bills, "find_one", lambda q, *a, **k: dict(stale) if q == {"_id": no} else real(q, *a, **k))
    with pytest.raises(bil.BillError, match="just changed by someone else"):
        bil.record_payment(db, no, method="cash", now_fn=now)
    monkeypatch.undo()
    assert len(db.bills.find_one({"_id": no})["payments"]) == 1


# ------------------------------------------------------------------ voids and refunds
def test_void_an_unpaid_bill_frees_its_orders(db):
    o = order(db)
    no = bil.create_bill(db, order_nos=[o["order_no"]], now_fn=now)["bill_no"]
    with pytest.raises(bil.BillError, match="approving manager"):
        bil.void_bill(db, no, reason="Wrong order billed", approved_by="")
    b = bil.void_bill(db, no, reason="Wrong order billed", approved_by="Asif", now_fn=now)
    assert b["status"] == bil.VOID and b["refunds"] == [] and "*** VOID ***" in bil.receipt_text(b)
    assert "bill_no" not in db.orders.find_one({"_id": o["order_no"]})
    assert bil.create_bill(db, order_nos=[o["order_no"]], now_fn=now)["bill_no"] == "BILL-2026-000002"


def test_void_a_paid_bill_refunds_and_day_close_counts_it(db, day):
    no = bill_for(db)["bill_no"]
    bil.record_payment(db, no, method="cash", tip=60, received=900, now_fn=now)
    b = bil.void_bill(db, no, reason="Customer complaint", approved_by="Asif", now_fn=now)
    assert b["refunds"][0]["amount"] == 840 and b["refunds"][0]["tip"] == 60 and b["paid"] == 0
    totals = dys.day_totals(db, dys.current_day(db, PECHS))
    assert totals["refunds_by_method"]["cash"] == 840 and totals["tips_refunded"] == 60
    assert totals["net_sales"] == 0 and totals["tips"] == 0
    assert totals["expected_cash"] == 5000 and totals["bills_voided"] == 1


# ------------------------------------------------------------------ Day Close
def test_only_one_open_day_per_branch(db, day):
    assert day["day_no"] == "DAY-2026-000001" and day["opening_float"] == 5000
    with pytest.raises(dys.DayError, match="already open") as again:
        dys.start_day(db, branch="PECHS", opening_float=1000, now_fn=now)
    assert again.value.status == 409
    assert dys.start_day(db, branch="Gulshan-e-Iqbal", opening_float=0, now_fn=now)["status"] == dys.OPEN
    with pytest.raises(dys.DayError, match="between 0"):
        dys.start_day(db, branch="PECHS", opening_float=-5, now_fn=now)


def test_cash_moves_and_expected_cash(db, day):
    no = bill_for(db)["bill_no"]
    bil.record_payment(db, no, method="cash", tip=40, now_fn=now)                  # +880 cash
    bil.record_payment(db, bill_for(db)["bill_no"], method="online", now_fn=now)  # not in the drawer
    dys.add_cash_move(db, branch_id=PECHS, kind="IN", amount=1000, reason="More change from the bank", now_fn=now)
    with pytest.raises(dys.DayError, match="approving manager"):
        dys.add_cash_move(db, branch_id=PECHS, kind="OUT", amount=300, reason="Ice supplier", now_fn=now)
    with pytest.raises(dys.DayError, match="cannot take out"):
        dys.add_cash_move(db, branch_id=PECHS, kind="OUT", amount=99999, reason="Ice supplier", approved_by="Asif", now_fn=now)
    dys.add_cash_move(db, branch_id=PECHS, kind="OUT", amount=300, reason="Ice supplier", approved_by="Asif", now_fn=now)
    t = dys.day_totals(db, dys.current_day(db, PECHS))
    assert t["sales_by_method"] == {"cash": 840, "card": 0, "online": 840} and t["tips"] == 40
    assert (t["cash_in"], t["cash_out"], t["net_sales"], t["bills_paid"]) == (1000, 300, 1680, 2)
    assert t["expected_cash"] == 5000 + 840 + 40 + 1000 - 300


def test_close_day_blind_count_note_float_and_lock(db, day, monkeypatch):
    bil.record_payment(db, bill_for(db)["bill_no"], method="cash", now_fn=now)     # expected 5840
    with pytest.raises(dys.DayError, match="short by PKR 40"):
        dys.close_day(db, branch_id=PECHS, counted_cash=5800, now_fn=now)
    closed = dys.close_day(db, branch_id=PECHS, counted_cash=5800, float_left=5000, note="Gave wrong change", by="Sana",
                           now_fn=now)
    assert (closed["status"], closed["expected_cash"], closed["over_short"], closed["to_bank"]) == ("CLOSED", 5840, -40, 800)
    assert closed["totals"]["net_sales"] == 840 and dys.current_day(db, PECHS) is None
    with pytest.raises(dys.DayError, match="Start Day first"):
        bil.record_payment(db, bill_for(db)["bill_no"], method="cash", now_fn=now)
    nxt = dys.start_day(db, branch="PECHS", opening_float=5000, now_fn=now)               # a new day can start again
    monkeypatch.setattr(config, "CASH_TOLERANCE_PKR", 50.0)
    assert dys.close_day(db, branch_id=PECHS, counted_cash=4990, now_fn=now)["note"] is None   # within tolerance
    assert nxt["day_no"] == "DAY-2026-000002"


def test_a_day_cannot_close_with_a_partly_paid_bill(db, day):
    no = bill_for(db)["bill_no"]
    bil.record_payment(db, no, method="card", amount=100, now_fn=now)
    with pytest.raises(dys.DayError, match="only partly paid"):
        dys.close_day(db, branch_id=PECHS, counted_cash=5000, now_fn=now)
    bil.record_payment(db, no, method="card", now_fn=now)
    unpaid = bill_for(db)["bill_no"]
    closed = dys.close_day(db, branch_id=PECHS, counted_cash=5000, now_fn=now)
    assert closed["unpaid_bills_at_close"] == [unpaid]


# ------------------------------------------------------------------ API
def test_api_day_bill_pay_close(client):
    assert client.post("/days/start", json={"branch": "PECHS", "opening_float": 2000}).status_code == 201
    o = client.post("/orders", json={"branch": "PECHS", "order_type": "pickup", "customer_name": "Ali Khan",
                                     "phone": "03001234567", "items": [{"menu_id": "MENU001", "quantity": 2}]}).json()
    assert [x["order_no"] for x in client.get(f"/bills/unbilled/{PECHS}").json()] == [o["order_no"]]
    b = client.post("/bills", json={"order_nos": [o["order_no"]]})
    assert b.status_code == 201
    no = b.json()["bill_no"]
    assert client.get(f"/bills/{no}/split", params={"parts": 3}).json()["amounts"] == [280, 280, 280]
    r = client.post(f"/bills/{no}/discount", json={"kind": "percent", "value": 10, "reason": "Regular guest", "approved_by": "Asif"})
    assert r.json()["total"] == 756
    assert client.post(f"/bills/{no}/payments", json={"method": "cash", "amount": 9999}).status_code == 422
    r = client.post(f"/bills/{no}/payments", json={"method": "cash", "tip": 44, "received": 1000})
    assert r.json()["status"] == "PAID" and r.json()["payments"][0]["change"] == 200
    assert "TOTAL (PKR)" in client.get(f"/bills/{no}/receipt").text
    current = client.get(f"/days/current/{PECHS}").json()
    assert "expected_cash" not in current["totals"] and current["totals"]["net_sales"] == 756   # blind
    assert client.post(f"/days/current/{PECHS}/cash-moves", json={"kind": "OUT", "amount": 100, "reason": "Ice"}).status_code == 403
    closed = client.post(f"/days/current/{PECHS}/close", json={"counted_cash": 2800})
    assert closed.status_code == 200 and closed.json()["expected_cash"] == 2800 and closed.json()["over_short"] == 0
    assert client.get(f"/days/current/{PECHS}").status_code == 409
    assert client.get("/days", params={"branch_id": PECHS}).json()[0]["status"] == "CLOSED"
    assert client.post(f"/bills/{no}/void", json={"reason": "Mistake", "approved_by": "Asif"}).status_code == 409  # no open day


# ------------------------------------------------------------------ staff app
def staff(monkeypatch, db):
    from tests.staffkit import open_staff_app
    return open_staff_app(monkeypatch, db)


def test_staff_start_day_bill_pay_cash_and_close(monkeypatch, db):
    o = svc.create_order(db, branch="PECHS", order_type="pickup", customer_name="Ali Khan", phone="03001234567",
                         items=[{"menu_id": "MENU001", "quantity": 2}])
    at = staff(monkeypatch, db)
    at.sidebar.radio(key="view").set_value("Bills").run()
    assert any("payments wait for **Start Day**" in w.value for w in at.warning)
    at.sidebar.radio(key="view").set_value("Day Close").run()
    at.number_input(key="day_float").set_value(3000).run()
    at.button(key="day_start").click().run()
    at.sidebar.radio(key="view").set_value("Bills").run()
    at.button(key=f"bill_{o['order_no']}").click().run()
    no = at.session_state["bill_pick"]
    at.selectbox(key=f"{no}_tipchoice").set_value("10%").run()
    at.number_input(key=f"{no}_received").set_value(1000).run()
    assert any("PKR 76" in c.value for c in at.caption)                              # 1000 - 840 - 84
    at.button(key=f"{no}_pay").click().run()
    assert not at.exception and db.bills.find_one({"_id": no})["status"] == "PAID"
    at.sidebar.radio(key="view").set_value("Day Close").run()
    dn = db.day_sessions.find_one()["_id"]
    assert not any(m.label == "Expected" for m in at.metric)                         # blind until counted
    at.number_input(key=f"count_input_{dn}").set_value(3924).run()
    at.button(key=f"count_go_{dn}").click().run()
    assert {m.label: m.value for m in at.metric}["Over / short"] == "0"
    at.button(key=f"close_go_{dn}").click().run()
    assert db.day_sessions.find_one()["status"] == "CLOSED" and db.day_sessions.find_one()["to_bank"] == 924


def test_staff_discount_and_void_in_the_bill_panel(monkeypatch, db):
    dys.start_day(db, branch="PECHS", opening_float=0)
    o = svc.create_order(db, branch="PECHS", order_type="pickup", customer_name="Ali Khan", phone="03001234567",
                         items=[{"menu_id": "MENU001", "quantity": 2}])
    no = bil.create_bill(db, order_nos=[o["order_no"]])["bill_no"]
    at = staff(monkeypatch, db)
    at.sidebar.radio(key="view").set_value("Bills").run()
    at.number_input(key=f"{no}_disc_value").set_value(10).run()
    assert any("Approved by you" in c.value for c in at.caption)                     # an admin approves by being logged in
    at.button(key=f"{no}_disc_go").click().run()
    bill = db.bills.find_one({"_id": no})
    assert bill["discount"]["amount"] == 84 and bill["discount"]["approved_by"] == "Test Admin" and not at.exception
    at.button(key=f"{no}_void_go").click().run()
    assert db.bills.find_one({"_id": no})["status"] == "VOID"
