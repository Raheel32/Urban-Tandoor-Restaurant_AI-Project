"""Riders (app/riders.py, docs/RIDERS.md): accounts and login, who carries an order, the cash at the door, handing it in and
Day Close, what the customer sees, the riders' API and the staff screens."""
from datetime import datetime, timedelta

import pytest

from app import bills as bil
from app import config
from app import days as dys
from app import orders as svc
from app import riders as rdr
from app import staff as stf
from app.money import ApprovalError
from chatbot.clock import PKT
from tests.staffkit import go, open_staff_app, screens

PECHS, GULSHAN = "UTG-KHI-001", "UTG-KHI-002"
IMRAN, BILAL = "+923331112223", "+923334445556"
T0 = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)


def at(minutes=0):
    return lambda: T0 + timedelta(minutes=minutes)


@pytest.fixture()
def riders(db):
    rdr.add(db, name="Imran", phone="0333 1112223", pin="5791", branch_ids=[PECHS], now_fn=at())
    rdr.add(db, name="Bilal", phone="0333 4445556", pin="8264", branch_ids=[PECHS, GULSHAN], now_fn=at())
    return db.riders.find_one({"_id": IMRAN}), db.riders.find_one({"_id": BILAL})


@pytest.fixture()
def day(db):
    return dys.start_day(db, branch="PECHS", opening_float=5000, by="Sana", now_fn=at())


def ready(db, payment="cash", qty=3, now=at()):
    o = svc.create_order(db, branch="PECHS", order_type="delivery", customer_name="Ali Khan", phone="0300 1234567",
                         address="House 14, Block 6, PECHS, Karachi", payment=payment,
                         items=[{"menu_id": "MENU001", "quantity": qty}], now_fn=now)
    for s in (svc.CONFIRMED, svc.READY):
        svc.change_status(db, o["order_no"], s, phone_confirmed=True, now_fn=now)
    return o["order_no"]


def delivered(db, rider, took="cash", **kw):
    no = ready(db, **kw)
    rdr.take(db, rider, no, now_fn=at(1))
    rdr.start(db, rider, no, now_fn=at(2))
    rdr.deliver(db, rider, no, took, now_fn=at(30))
    return no


def amount(db, no):
    return db.orders.find_one({"_id": no})["rider_cash"]["amount"]


def manager(db):
    stf.create_first_admin(db, username="owner", name="Raheel", pin="5791")
    return stf.approve(db, "cash_out.approve", user=stf.get_user(db, "owner"))


# ------------------------------------------------------------------ accounts
def test_login_with_phone_or_name(db, riders):
    for who in ("0333 1112223", "+92 333 1112223", "imran", " Imran "):
        out = rdr.login(db, who, "5791")
        assert out["rider"]["name"] == "Imran" and rdr.for_token(db, out["token"])["_id"] == IMRAN
    assert "pin" not in str(out).lower() and out["token"] not in str(list(db.rider_sessions.find()))
    for who, pin in (("imran", "0000"), ("nobody", "5791"), ("0333 9999999", "5791")):
        with pytest.raises(rdr.RiderError) as e:
            rdr.login(db, who, pin)
        assert e.value.status == 401 and str(e.value) == "Naam / number ya PIN ghalat hai."


def test_wrong_pins_pause_and_a_new_pin_ends_old_logins(db, riders):
    token = rdr.login(db, "imran", "5791")["token"]
    for _ in range(config.CUSTOMER_MAX_FAILED_LOGINS):
        with pytest.raises(rdr.RiderError):
            rdr.login(db, "imran", "1111")
    with pytest.raises(rdr.RiderError) as e:
        rdr.login(db, "imran", "5791")
    assert e.value.status == 423
    rdr.update(db, IMRAN, new_pin="7351")
    assert rdr.for_token(db, token) is None and rdr.login(db, "imran", "7351")
    token = rdr.login(db, "imran", "7351")["token"]
    rdr.update(db, IMRAN, active=False)
    assert rdr.for_token(db, token) is None
    with pytest.raises(rdr.RiderError):
        rdr.login(db, "imran", "7351")


@pytest.mark.parametrize("change, words", [({"name": "imran"}, "already a rider called"), ({"phone": "0333 1112223"}, "already exists"),
                                           ({"phone": "12345"}, "mobile number"), ({"pin": "1234"}, "easy to guess"),
                                           ({"branch_ids": []}, "at least one branch")])
def test_bad_riders_are_refused(db, riders, change, words):
    with pytest.raises(rdr.RiderError, match=words):
        rdr.add(db, **{"name": "Kashif", "phone": "0345 7778889", "pin": "5791", "branch_ids": [PECHS], **change})


# ------------------------------------------------------------------ who carries it
def test_only_the_first_rider_gets_an_order(db, riders):
    imran, bilal = riders
    no = ready(db)
    assert [o["order_no"] for o in rdr.board(db, bilal)["ready"]] == [no]
    rdr.take(db, imran, no)
    with pytest.raises(rdr.RiderError, match="kisi aur rider"):
        rdr.take(db, bilal, no)
    for do in (rdr.start, rdr.deliver, rdr.release):
        with pytest.raises(rdr.RiderError, match="aap ke paas nahi"):
            do(db, bilal, no)
    rdr.release(db, imran, no)
    rdr.take(db, bilal, no)
    rdr.start(db, bilal, no)
    with pytest.raises(rdr.RiderError, match="wapas nahi"):
        rdr.release(db, bilal, no)


def test_staff_choose_and_change_the_rider(db, riders):
    imran, bilal = riders
    no = ready(db)
    rdr.assign(db, no, IMRAN, by="Sana")
    assert rdr.board(db, imran)["mine"][0]["order_no"] == no and not rdr.board(db, bilal)["ready"]
    rdr.assign(db, no, BILAL, by="Sana")
    assert not rdr.board(db, imran)["mine"] and rdr.board(db, bilal)["mine"]
    assert "rider" not in rdr.assign(db, no, None, by="Sana")
    rdr.update(db, BILAL, branch_ids=[GULSHAN])
    with pytest.raises(rdr.RiderError, match="does not work at this branch"):
        rdr.assign(db, no, BILAL)
    fresh = svc.create_order(db, branch="PECHS", order_type="pickup", customer_name="Ali Khan", phone="0300 1234567",
                             items=[{"menu_id": "MENU001", "quantity": 1}])["order_no"]
    with pytest.raises(rdr.RiderError):
        rdr.assign(db, fresh, IMRAN)


def test_a_rider_sees_the_customer_only_for_their_own_open_order(db, riders):
    imran, _ = riders
    no = ready(db)
    assert "1234567" not in str(rdr.board(db, imran)) and "Ali Khan" not in str(rdr.board(db, imran))
    rdr.take(db, imran, no)
    assert rdr.board(db, imran)["mine"][0]["phone"] == "+923001234567"
    rdr.start(db, imran, no)
    rdr.deliver(db, imran, no, "cash")
    assert "1234567" not in str(rdr.board(db, imran)["today"])


def test_unchecked_online_payment_cannot_leave(db, riders):
    no = ready(db, payment="online")
    rdr.take(db, riders[0], no)
    with pytest.raises(rdr.RiderError, match="online payment"):
        rdr.start(db, riders[0], no)
    svc.confirm_transfer(db, no, by="Sana")
    rdr.start(db, riders[0], no)
    assert rdr.board(db, riders[0])["mine"][0]["due_pkr"] == 0
    rdr.deliver(db, riders[0], no)
    assert rdr.outstanding(db, PECHS) == []


# ------------------------------------------------------------------ the cash
def test_exact_cash_becomes_payments_and_the_drawer_is_right(db, riders, day):
    a, b = delivered(db, riders[0]), delivered(db, riders[0], qty=4)
    owed = amount(db, a) + amount(db, b)
    assert rdr.outstanding(db, PECHS)[0]["cash"] == owed == rdr.board(db, riders[0])["cash_pkr"]
    assert dys.day_totals(db, day)["expected_cash"] == 5000                    # not in the drawer yet
    rdr.hand_in(db, branch_id=PECHS, phone=IMRAN, order_nos=[a, b], counted=owed, by="Sana", now_fn=at(60))
    assert dys.day_totals(db, day)["expected_cash"] == 5000 + owed
    assert bil.bill_for_order(db, a)["status"] == "PAID" and bil.bill_for_order(db, a)["total"] == amount(db, a)
    assert rdr.outstanding(db, PECHS) == [] and rdr.board(db, riders[0], now_fn=at(60))["cash_pkr"] == 0
    with pytest.raises(rdr.RiderError):                                        # the same money cannot be handed in twice
        rdr.hand_in(db, branch_id=PECHS, phone=IMRAN, order_nos=[a, b], counted=owed, now_fn=at(61))


def test_missing_cash_needs_a_note_and_a_manager(db, riders, day):
    no = delivered(db, riders[0])
    owed, boss = amount(db, no), manager(db)
    args = dict(branch_id=PECHS, phone=IMRAN, order_nos=[no], counted=owed - 100, now_fn=at(60))
    with pytest.raises(rdr.RiderError, match="100 is missing"):
        rdr.hand_in(db, **args, approved_by=boss)
    with pytest.raises(ApprovalError):
        rdr.hand_in(db, **args, note="wrong change")
    assert db.orders.find_one({"_id": no})["rider_cash"]["status"] == "with_rider" and db.bills.count_documents({}) == 0
    d = rdr.hand_in(db, **args, note="wrong change", approved_by=boss)
    assert d["difference"] == -100 and dys.day_totals(db, day)["expected_cash"] == 5000 + owed - 100
    assert "Imran" in dys.cash_moves(db, day["day_no"])[0]["reason"] and bil.bill_for_order(db, no)["status"] == "PAID"


def test_extra_cash_goes_into_the_drawer(db, riders, day):
    no = delivered(db, riders[0])
    rdr.hand_in(db, branch_id=PECHS, phone=IMRAN, order_nos=[no], counted=amount(db, no) + 50, now_fn=at(60))
    assert dys.day_totals(db, day)["expected_cash"] == 5000 + amount(db, no) + 50


def test_no_open_day_and_wrong_orders(db, riders):
    no = delivered(db, riders[0])
    with pytest.raises(rdr.RiderError, match="Start Day first"):
        rdr.hand_in(db, branch_id=PECHS, phone=IMRAN, order_nos=[no], counted=amount(db, no))
    dys.start_day(db, branch="PECHS", opening_float=0, now_fn=at())
    for nos in ([], ["ORD-2026-999999"], [no, "ORD-2026-999999"]):
        with pytest.raises(rdr.RiderError, match="Choose the orders"):
            rdr.hand_in(db, branch_id=PECHS, phone=IMRAN, order_nos=nos, counted=1)
    with pytest.raises(rdr.RiderError, match="Choose the orders"):            # somebody else's order
        rdr.hand_in(db, branch_id=PECHS, phone=BILAL, order_nos=[no], counted=amount(db, no))


def test_a_discount_after_the_bill_and_a_cashier_who_was_faster(db, riders, day):
    no = ready(db)
    bill = bil.create_bill(db, order_nos=[no], now_fn=at())
    bil.record_payment(db, bill["bill_no"], method="cash", amount=200, now_fn=at())
    rdr.take(db, riders[0], no), rdr.start(db, riders[0], no)
    assert rdr.board(db, riders[0])["mine"][0]["due_pkr"] == bill["total"] - 200      # only what is left
    rdr.deliver(db, riders[0], no, "cash", now_fn=at(30))
    bil.record_payment(db, bill["bill_no"], method="cash", now_fn=at(40))             # taken on the Bills screen
    assert rdr.outstanding(db, PECHS) == []                                           # so nothing is owed any more


def test_tax_is_collected_too(db, riders, day, monkeypatch):
    monkeypatch.setattr(config, "TAX_PERCENT", 16)
    no = delivered(db, riders[0])
    rdr.hand_in(db, branch_id=PECHS, phone=IMRAN, order_nos=[no], counted=amount(db, no), now_fn=at(60))
    assert bil.bill_for_order(db, no)["balance"] == 0


def test_card_at_the_door(db, riders, day):
    no = delivered(db, riders[0], took="card")
    r = rdr.outstanding(db, PECHS)[0]
    assert r["cash"] == 0 and r["cards"][0]["order_no"] == no
    rdr.confirm_card(db, no, reference="4471", by="Sana", now_fn=at(60))
    assert bil.bill_for_order(db, no)["payments"][0]["method"] == "card" and rdr.outstanding(db, PECHS) == []
    assert dys.day_totals(db, day)["expected_cash"] == 5000
    with pytest.raises(rdr.RiderError, match="already confirmed"):
        rdr.confirm_card(db, no)


def test_staff_pressing_delivered_also_counts_the_riders_cash(db, riders, day):
    no = ready(db)
    rdr.assign(db, no, IMRAN)
    svc.change_status(db, no, svc.OUT_FOR_DELIVERY)
    svc.change_status(db, no, svc.COMPLETED)
    assert rdr.outstanding(db, PECHS)[0]["name"] == "Imran"
    other = ready(db)                                                                 # without a rider: as before
    svc.change_status(db, other, svc.OUT_FOR_DELIVERY)
    assert "rider_cash" not in svc.change_status(db, other, svc.COMPLETED)


def test_day_close_remembers_cash_still_with_riders(db, riders, day):
    no = delivered(db, riders[0])
    closed = dys.close_day(db, branch_id=PECHS, counted_cash=5000, now_fn=at(90))
    assert closed["rider_cash_at_close"] == [{"name": "Imran", "cash": amount(db, no), "orders": 1}] and closed["over_short"] == 0


# ------------------------------------------------------------------ what the customer sees
def test_the_customer_sees_the_rider_only_on_the_way(db, riders):
    no = ready(db)
    rdr.assign(db, no, IMRAN)
    assert "rider" not in svc.customer_view(svc.get_order(db, no))
    rdr.start(db, riders[0], no)
    assert svc.customer_view(svc.get_order(db, no))["rider"] == {"name": "Imran", "phone": "0333 1112223"}
    rdr.deliver(db, riders[0], no, "cash")
    assert "rider" not in svc.customer_view(svc.get_order(db, no))


def test_whatsapp_names_the_rider(db, riders, monkeypatch):
    from app import whatsapp as wa
    fake = wa.FakeClient()
    wa.set_client(fake)
    try:
        no = ready(db)
        db.orders.update_one({"_id": no}, {"$set": {"whatsapp_to": "923001234567"}})
        db.whatsapp_chats.insert_one({"_id": "923001234567", "last_in": at()().isoformat()})
        rdr.take(db, riders[0], no, now_fn=at(1))
        rdr.start(db, riders[0], no, now_fn=at(2))
        assert "Rider: Imran, 0333 1112223" in fake.sent[-1]["text"]["body"]
    finally:
        wa.set_client(None)


# ------------------------------------------------------------------ the riders' API
def test_the_rider_api(client, db, riders):
    assert client.get("/rider/board").status_code == 401
    assert client.post("/rider/login", json={"who": "imran", "pin": "0000"}).status_code == 401
    h = {"Authorization": "Bearer " + client.post("/rider/login", json={"who": "0333 1112223", "pin": "5791"}).json()["token"]}
    no = ready(db)
    assert client.post(f"/rider/orders/{no}/take", headers=h).json()["mine"][0]["order_no"] == no
    assert client.post(f"/rider/orders/{no}/start", headers=h).json()["mine"][0]["status"] == "OUT_FOR_DELIVERY"
    assert client.post(f"/rider/orders/{no}/deliver", json={"took": "gold"}, headers=h).status_code == 422
    out = client.post(f"/rider/orders/{no}/deliver", json={"took": "cash"}, headers=h).json()
    assert out["mine"] == [] and out["cash_pkr"] == amount(db, no) and out["today"][0]["money"] == "with_rider"
    client.post("/rider/logout", headers=h)
    assert client.get("/rider/board", headers=h).status_code == 401
    from app import customers                                                          # a customer's login is not a rider's
    customers.register(db, phone="0300 1234567", name="Ali Khan", pin="4826")
    token = customers.login(db, phone="0300 1234567", pin="4826")["token"]
    assert client.get("/rider/board", headers={"Authorization": f"Bearer {token}"}).status_code == 401


# ------------------------------------------------------------------ the staff app
def test_staff_choose_a_rider_and_take_the_cash(monkeypatch, db, riders):
    no = ready(db)
    at_ = go(open_staff_app(monkeypatch, db), "Pickup & delivery")
    at_.selectbox(key=f"{no}_rider").set_value(IMRAN).run()
    assert not at_.exception and db.orders.find_one({"_id": no})["rider"]["name"] == "Imran"
    rdr.start(db, riders[0], no), rdr.deliver(db, riders[0], no, "cash")
    dys.start_day(db, branch="PECHS", opening_float=1000)
    at_ = go(at_, "Day Close")
    assert any("still with riders" in w.value for w in at_.warning)
    at_ = go(at_, "Riders")
    assert not at_.exception
    at_.number_input(key=f"hand_{IMRAN}_cash").set_value(float(amount(db, no))).run()
    at_.button(key=f"hand_{IMRAN}_go").click().run()
    assert not at_.exception and any("Exact" in s.value for s in at_.success) and rdr.outstanding(db, PECHS) == []


def test_staff_add_and_change_a_rider(monkeypatch, db):
    at_ = go(open_staff_app(monkeypatch, db), "Riders")
    at_.text_input(key="rn_name").set_value("Kashif")
    at_.text_input(key="rn_phone").set_value("0345 7778889")
    at_.text_input(key="rn_pin").set_value("5791")
    at_.button(key="rn_go").click().run()
    assert not at_.exception and rdr.login(db, "kashif", "5791")["rider"]["branch_ids"] == [PECHS]
    phone = "+923457778889"
    at_.toggle(key=f"re_{phone}_active").set_value(False)
    at_.button(key=f"re_{phone}_save").click().run()
    assert not at_.exception and rdr.list_riders(db) == [] and "5791" not in str(at_.session_state)


def test_who_sees_the_riders_screen(monkeypatch, db, riders):
    cashier = go(open_staff_app(monkeypatch, db, username="cash", name="Sana", role="cashier"), "Riders")
    assert "Riders" in screens(cashier) and not any(b.key == "rn_go" for b in cashier.button)
    assert "Riders" not in screens(open_staff_app(monkeypatch, db, username="cook", name="Ali", role="kitchen"))
