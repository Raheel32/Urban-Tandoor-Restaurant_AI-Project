"""Expenses, salaries, profit, promo codes, messages on the phone and the tax practice mode."""
from datetime import timedelta

import pytest

from app import bills as bil, days, expenses as exp, loyalty, orders as svc, payroll as prl, profit, promos, push, riders as rdr, taxinvoice as tax
from chatbot.clock import now_pkt
from tests.test_chat_api import PICKUP, api, chat_with_biryani, llm, new_chat     # noqa: F401
from tests.test_dash import GULSHAN, PECHS, As, admin     # noqa: F401
from tests.test_staff_orders_raast import new

NOW = now_pkt()
MONTH = NOW.date().isoformat()[:7]


@pytest.fixture
def open_day(db, admin):
    admin.do("day.start", opening_float=5000)
    return db


def drawer(db):
    return days.day_totals(db, days.current_day(db, PECHS))["expected_cash"]


# ---------------------------------------------------------------- expenses
def test_an_expense_from_the_drawer_and_back(client, db, admin, open_day):
    boss = As(client, db, "manager")
    assert As(client, db, "cashier").do("expense.add", category="Gas", amount=500).status_code == 403
    body = {"category": "Gas", "amount": 500, "paid_from": "drawer", "payee": "SSGC", "key": "a"}
    assert boss.do("expense.add", **body).status_code == 200 and drawer(db) == 4500
    assert boss.do("expense.add", **body).status_code == 200 and drawer(db) == 4500                  # pressed twice
    assert boss.do("expense.add", category="Rent", amount=90000, paid_from="bank", monthly=True).status_code == 200
    assert drawer(db) == 4500
    d = boss.get("expenses").json()
    assert d["total"] == 90500 and d["by_category"][0] == {"category": "Rent", "amount": 90000}
    no = next(r["expense_no"] for r in d["rows"] if r["category"] == "Gas")
    assert boss.do("expense.cancel", expense_no=no).status_code >= 400                               # a reason is needed
    assert boss.do("expense.cancel", expense_no=no, reason="Typed twice").status_code == 200 and drawer(db) == 5000
    assert boss.do("expense.cancel", expense_no=no, reason="Typed twice").status_code == 409 and drawer(db) == 5000
    assert boss.get("expenses").json()["total"] == 90000 and admin.get("expenses", branch=GULSHAN).json()["rows"] == []


@pytest.mark.parametrize("bad", [{"category": "Fun"}, {"amount": 0}, {"amount": -5}, {"amount": "nan"}, {"amount": "Infinity"}, {"date": "2020-01-01"},
                                 {"date": "2099-01-01"}, {"paid_from": "pocket"}, {"paid_from": "drawer", "date": (NOW.date() - timedelta(days=1)).isoformat()}])
def test_expenses_with_mistakes(db, admin, open_day, bad):
    assert admin.do("expense.add", **{"category": "Gas", "amount": 500, "paid_from": "bank", **bad}).status_code >= 400
    assert db["expenses"].count_documents({}) == 0


def test_monthly_expenses_are_remembered(db):
    first = NOW.replace(day=1)
    before = first - timedelta(days=3)
    exp.add(db, branch_id=PECHS, category="Rent", amount=90000, payee="Mr Khan", monthly=True, by="x", now_fn=lambda: before)
    assert [r["category"] for r in exp.overview(db, PECHS, None, NOW)["not_yet"]] == ["Rent"]
    exp.add(db, branch_id=PECHS, category="Rent", amount=90000, payee="Mr Khan", monthly=True, by="x", now_fn=lambda: NOW)
    assert exp.overview(db, PECHS, None, NOW)["not_yet"] == []


# ---------------------------------------------------------------- salaries
@pytest.fixture
def sana(client, db, admin):
    who = As(client, db, "cashier")
    who.name = db["staff_users"].find_one({"role": "cashier"})["_id"]
    return who


def absent(db, name, n, month=MONTH):
    for i in range(n):
        db["attendance"].insert_one({"_id": f"{PECHS}:{month}-{i + 1:02d}:{name}", "branch_id": PECHS, "date": f"{month}-{i + 1:02d}", "username": name,
                                     "name": name, "status": "ABSENT", "stays": [], "open": False, "version": 1})


def row(admin, name, **q):
    return next(r for r in admin.get("salaries", **q).json()["rows"] if r["username"] == name)


def test_a_monthly_salary_with_absent_days_and_an_advance(client, db, admin, open_day, sana):
    assert As(client, db, "manager").get("salaries").status_code == 403 and sana.get("salaries").status_code == 403          # private
    assert admin.do("salary.set", username=sana.name, kind="monthly", amount=60000).status_code == 200
    absent(db, sana.name, 2)
    assert admin.do("salary.entry", username=sana.name, month=MONTH, kind="advance", amount=1000, paid_from="drawer").status_code == 200
    assert drawer(db) == 4000
    assert admin.do("salary.entry", username=sana.name, month=MONTH, kind="deduction", amount=100).status_code >= 400          # why?
    admin.do("salary.entry", username=sana.name, month=MONTH, kind="bonus", amount=5000, note="Eid")
    r = row(admin, sana.name)
    assert (r["base"], r["suggested_absent"], r["gross"], r["advance"]) == (60000, 4000, 65000, 1000)
    pay = {"username": sana.name, "month": MONTH, "paid_from": "bank"}
    assert admin.do("salary.pay", **pay, absent_deduction=2000, expected=64000).status_code == 409             # not what it really is
    assert admin.do("salary.pay", **pay, absent_deduction=2000, expected=62000).status_code == 200             # the manager's own decision
    assert admin.do("salary.pay", **pay, absent_deduction=2000, expected=62000).status_code == 409             # never twice
    admin.do("salary.set", username=sana.name, kind="monthly", amount=90000)
    assert row(admin, sana.name)["slip"]["net"] == 62000                                                         # frozen
    assert admin.do("salary.entry", username=sana.name, month=MONTH, kind="bonus", amount=1).status_code == 409
    assert prl.cost(db, PECHS, MONTH)["total"] == 63000                                                         # the advance is a part of it
    assert not any("62" in (x.get("detail") or "") for x in db["activity_log"].find({"action": "salary.paid"}))          # no amounts in the log
    assert admin.do("salary.cancel", username=sana.name, month=MONTH, reason="Wrong amount").status_code == 200
    assert admin.do("salary.pay", **pay, absent_deduction=0, expected=94000).status_code == 200


def test_salary_by_the_hour_and_from_the_drawer(db, admin, open_day, sana):
    admin.do("salary.set", username=sana.name, kind="hourly", amount=300)
    db["attendance"].insert_one({"_id": "x", "branch_id": PECHS, "date": f"{MONTH}-01", "username": sana.name, "name": "S", "status": "PRESENT", "version": 1, "open": False,
                                 "stays": [{"in": f"{MONTH}-01T10:00:00+05:00", "out": f"{MONTH}-01T17:30:00+05:00"}]})
    assert row(admin, sana.name)["base"] == 2250
    pay = {"username": sana.name, "month": MONTH, "paid_from": "drawer", "expected": 2250}
    assert admin.do("salary.pay", **pay).status_code == 200 and drawer(db) == 2750
    admin.do("salary.cancel", username=sana.name, month=MONTH, reason="Mistake")
    assert drawer(db) == 5000
    admin.do("expense.add", category="Gas", amount=4000, paid_from="drawer")
    assert admin.do("salary.pay", **pay).status_code == 409 and row(admin, sana.name)["slip"] is None             # not enough cash: not paid


def test_advances_never_make_a_negative_salary(db, admin, open_day, sana):
    admin.do("salary.set", username=sana.name, kind="monthly", amount=10000)
    admin.do("salary.entry", username=sana.name, month=MONTH, kind="advance", amount=12000, paid_from="bank")
    r = admin.do("salary.pay", username=sana.name, month=MONTH, paid_from="bank", expected=-2000)
    assert r.status_code == 409 and "2,000 more" in r.json()["detail"]
    entry = row(admin, sana.name)["entries"][0]["id"]
    assert admin.do("salary.entry", remove=entry).status_code == 200 and row(admin, sana.name)["advance"] == 0


# ---------------------------------------------------------------- profit
def test_the_profit_adds_up_and_says_what_is_missing(client, db, admin, open_day, sana):
    assert As(client, db, "manager").get("profit").status_code == 403
    b = new(admin, pay=True).json()
    svc.change_status(db, b["order_no"], svc.READY)
    svc.change_status(db, b["order_no"], svc.COMPLETED)
    admin.do("bill.pay", bill_no=b["bill_no"], method="cash")
    admin.do("expense.add", category="Gas", amount=100, paid_from="bank")
    admin.do("salary.set", username=sana.name, kind="monthly", amount=200)
    p = admin.get("profit").json()
    assert p["sales"] == 840 and p["food"] > 0 and p["expenses_total"] == 100 and p["salaries"] == 0
    assert p["profit"] == pytest.approx(840 - p["food"] - p["waste"] - 100)
    said = " ".join(p["missing"])
    assert "Salary not paid yet" in said and "No rent" in said and "No gas" not in said
    admin.do("salary.pay", username=sana.name, month=MONTH, paid_from="bank", expected=200)
    q = admin.get("profit").json()
    assert q["profit"] == pytest.approx(p["profit"] - 200) and q["months"][-1]["profit"] == q["profit"]
    assert admin.get("profit", branch=GULSHAN).json()["sales"] == 0 and admin.get("profit", branch=GULSHAN, all="1").json()["sales"] == 840


def test_tax_is_not_profit(db, admin, open_day, monkeypatch):
    monkeypatch.setattr(bil.config, "TAX_PERCENT", 10)
    no = new(admin, pay=True).json()["bill_no"]
    admin.do("bill.pay", bill_no=no, method="cash")
    p = profit.month(db, PECHS, None, now_pkt())
    assert (p["taken"], p["tax"], p["sales"]) == (924, 84, 840)


# ---------------------------------------------------------------- promo codes
def code(admin, **x):
    return admin.do("promo.save", **{"new": True, "code": "eid 10", "kind": "percent", "value": 10, "once": True, "on": True, "everywhere": True, **x})


ORDER = {"branch": PECHS, "order_type": "pickup", "customer_name": "Ali Khan", "phone": "0300 1234567", "items": [{"menu_id": "MENU001", "quantity": 2}]}


def test_a_code_from_the_order_to_the_bill_and_back(client, db, admin, open_day):
    assert As(client, db, "cashier").do("promo.save", new=True, code="FREE", kind="percent", value=50).status_code == 403
    assert code(admin).status_code == 200 and code(admin).status_code == 409
    d = svc.prepare_order(db, **ORDER, promo_code="Eid10")
    assert d["promo"]["amount"] == 84 and d["total_pkr"] == 756 and db["promo_uses"].count_documents({}) == 0          # looking uses nothing
    o = svc.create_order(db, source="staff", **ORDER, promo_code="EID10")
    assert promos.overview(db, now_pkt())[0]["used"] == 1
    with pytest.raises(svc.OrderError, match="already used"):
        svc.create_order(db, source="staff", **ORDER, promo_code="EID10")
    b = bil.create_bill(db, order_nos=[o["order_no"]])
    assert b["discount"]["amount"] == 84 and b["total"] == o["total_pkr"] == 756 == bil.customer_receipt(b)["total_pkr"]
    admin.do("bill.void", bill_no=b["bill_no"], reason="Guest left", detail="x")
    svc.change_status(db, o["order_no"], svc.REJECTED, reason="Too busy")
    assert promos.overview(db, now_pkt())[0]["used"] == 0                                                          # the guest may use it again
    svc.create_order(db, source="staff", **ORDER, promo_code="EID10")


def test_a_rider_collects_the_total_after_the_code(db, admin, open_day):
    code(admin)
    o = svc.create_order(db, source="staff", **{**ORDER, "order_type": "delivery"}, address="House 4, Block 2, PECHS, Karachi", promo_code="EID10")
    assert rdr.due(db, db["orders"].find_one({"_id": o["order_no"]})) == o["total_pkr"]


def test_the_last_code_goes_to_one_person(db, admin, open_day):
    code(admin, max_uses=1, once=False)
    a = svc.prepare_order(db, **ORDER, promo_code="EID10")["promo"]
    promos.take(db, a, phone=None, now=NOW)
    with pytest.raises(promos.PromoError, match="used up"):
        promos.take(db, a, phone=None, now=NOW)                                                                    # both had seen the discount
    assert db["promo_codes"].find_one()["used"] == 1 and db["promo_uses"].count_documents({}) == 1
    before, held = db["orders"].count_documents({}), {r["_id"]: r.get("reserved") for r in db["branch_stock"].find()}
    with pytest.raises(svc.OrderError):
        svc.create_order(db, source="staff", **ORDER, promo_code="EID10")
    assert db["orders"].count_documents({}) == before and held == {r["_id"]: r.get("reserved") for r in db["branch_stock"].find()}


@pytest.mark.parametrize("rule, said", [({"min_order": 5000}, "or more"), ({"types": ["delivery"]}, "only for delivery"), ({"until": "2026-01-01"}, "is over"),
                                        ({"start": "2090-01-01"}, "starts on"), ({"on": False}, "not valid")])
def test_the_rules_of_a_code(db, admin, open_day, rule, said):
    code(admin, **rule)
    with pytest.raises(svc.OrderError, match=said):
        svc.prepare_order(db, **ORDER, promo_code="EID10")


def test_codes_that_would_give_the_food_away(db, admin):
    assert code(admin, value=90).status_code >= 400 and code(admin, kind="amount", value=500).status_code >= 400
    assert code(admin, value="nan").status_code >= 400 and code(admin, code="A").status_code >= 400
    assert code(admin, kind="amount", value=500, min_order=1000).status_code == 200


def test_staff_type_a_code_on_a_bill(client, db, admin, open_day):
    code(admin, most=50)
    cashier = As(client, db, "cashier")
    b = new(cashier, pay=True).json()["bill_no"]
    assert cashier.do("bill.code", bill_no=b, code="EID10").status_code == 409                                      # once per customer: who?
    assert cashier.do("bill.code", bill_no=b, code="EID10", phone="0300 1234567").status_code == 200                # no manager needed
    assert bil.get_bill(db, b)["total"] == 790
    assert cashier.do("bill.code", bill_no=b, code="EID10", phone="0301 1234567").status_code == 409
    admin.do("bill.discount", bill_no=b, kind="amount", value=100, reason="Regular guest", detail="x")               # replaces the code
    assert promos.overview(db, now_pkt())[0]["used"] == 0 and bil.get_bill(db, b)["total"] == 740


def test_points_and_a_code_together(db, admin, open_day):
    phone = "+923001234567"
    db[loyalty.ACCOUNTS].insert_one({"_id": phone, "points": 5000, "earned": 5000, "orders": 3, "name": "Ali"})
    code(admin, value=50)
    d = svc.prepare_order(db, **ORDER, promo_code="EID10", account=phone, points=True)
    assert d["total_pkr"] == 840 - 420 - d["points"]["used"] > 0


# ---------------------------------------------------------------- messages on the phone
SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "p256dh": "B" * 87, "auth": "a" * 22}


def test_a_message_when_the_order_is_ready(db, admin, open_day, monkeypatch):
    sent = []
    monkeypatch.setattr(push, "_send", lambda db, sub, data: sent.append(data) or 201)
    monkeypatch.setattr(push._pool, "submit", lambda f, *a: f(*a))
    no = new(admin, type="pickup", name="Ali Khan", phone="0300 1234567").json()["order_no"]
    svc.change_status(db, no, svc.READY)
    assert sent == []                                                                                              # nobody asked for it
    push.subscribe(db, no, SUB)
    svc.change_status(db, no, svc.CONFIRMED)
    svc.change_status(db, no, svc.READY)
    assert len(sent) == 2 and "tayyar" in sent[1] and no in sent[1] and "Ali" not in sent[1] and "0300" not in sent[1]
    monkeypatch.setattr(push, "_send", lambda db, sub, data: 410)                                                   # switched off on the phone
    svc.change_status(db, no, svc.CONFIRMED)
    assert db["push_subs"].count_documents({}) == 0


def test_the_phone_can_read_what_is_sent(db, monkeypatch):
    """The real encryption and signature; only the call to Google is replaced."""
    import http_ece
    import requests
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    phone, auth, seen = ec.generate_private_key(ec.SECP256R1()), b"0123456789abcdef", {}
    point = phone.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)

    def post(url, data=None, headers=None, **more):
        seen.update(url=url, data=data, headers={k.lower(): v for k, v in headers.items()})
        r = requests.Response()
        r.status_code = 201
        return r
    monkeypatch.setattr(requests, "post", post)
    sub = {"endpoint": SUB["endpoint"], "keys": {"p256dh": push._b64(point), "auth": push._b64(auth)}}
    assert push._send(db, sub, "Tayyar hai") == 201
    assert http_ece.decrypt(seen["data"], private_key=phone, auth_secret=auth, version="aes128gcm") == b"Tayyar hai"
    assert seen["url"] == SUB["endpoint"] and push.public_key(db) in seen["headers"]["authorization"]


@pytest.mark.parametrize("url", ["http://fcm.googleapis.com/x", "https://localhost/x", "https://169.254.169.254/x", "https://evil.com/fcm.googleapis.com",
                                 "https://fcm.googleapis.com.evil.com/x", "https://fcm.googleapis.com:8080/x", "https://a@fcm.googleapis.com/x", "https://[bad", ""])
def test_only_real_push_services(db, url):
    with pytest.raises(push.PushError):
        push.subscribe(db, "ORD-1", {**SUB, "endpoint": url})


def test_messages_only_for_your_own_order(api, db):                            # noqa: F811
    assert api.get("/chat/push/key").json()["key"] == push.public_key(db) and len(push.public_key(db)) == 87
    sid, _ = chat_with_biryani(api)
    seen = api.post(f"/chat/{sid}/checkout/review", json=PICKUP).json()
    no = api.post(f"/chat/{sid}/checkout/place", json={"token": seen["token"]}).json()["order"]["order_no"]
    other = new_chat(api)["sid"]
    assert api.post(f"/chat/{other}/orders/{no}/push", json=SUB).status_code == 404 and db["push_subs"].count_documents({}) == 0
    assert api.post(f"/chat/{sid}/orders/{no}/push", json={**SUB, "endpoint": "https://localhost/x"}).status_code == 422
    assert api.post(f"/chat/{sid}/orders/{no}/push", json=SUB).status_code == 200 and db["push_subs"].count_documents({}) == 1


def test_the_customer_types_a_code_in_the_app(api, db):                       # noqa: F811
    promos.save(db, code="EID10", kind="percent", value=10, new=True, on=True, once=True, by="x")
    sid, _ = chat_with_biryani(api)
    first = api.post(f"/chat/{sid}/checkout/review", json=PICKUP).json()
    assert api.post(f"/chat/{sid}/checkout/code", json={"code": "WRONG"}).status_code in (404, 409, 422)
    on = api.post(f"/chat/{sid}/checkout/code", json={"code": "eid10"}).json()
    assert on["review"]["total_pkr"] == 756 and on["review"]["promo"] == {"code": "EID10", "discount_pkr": 84}
    assert api.post(f"/chat/{sid}/checkout/place", json={"token": first["token"]}).status_code == 409           # only the total they saw last
    off = api.post(f"/chat/{sid}/checkout/code", json={"code": ""}).json()
    assert off["review"]["total_pkr"] == 840
    on = api.post(f"/chat/{sid}/checkout/code", json={"code": "eid10"}).json()
    o = api.post(f"/chat/{sid}/checkout/place", json={"token": on["token"]}).json()["order"]
    assert o["promo"] == {"code": "EID10", "amount_pkr": 84}
    assert o["total_pkr"] == 756 and db["promo_uses"].count_documents({}) == 1


# ---------------------------------------------------------------- tax: practice only
def test_tax_invoices_are_off_and_never_live(client, db, admin, open_day, monkeypatch):
    calls = []
    monkeypatch.setattr(tax, "_post", lambda body: calls.append(body) or {"resCode": "00", "srbInvoiceId": "T1"})
    b = new(admin, pay=True).json()["bill_no"]
    admin.do("bill.pay", bill_no=b, method="cash")
    assert admin.get("tax").json()["mode"] == "off" and admin.get("tax").json()["rows"] == []
    assert As(client, db, "manager").get("tax").status_code == 403
    assert admin.do("tax.save", mode="live").status_code >= 400 and admin.do("tax.save", mode="practice").status_code >= 400          # rates needed
    assert admin.do("tax.save", mode="practice", rate_cash=15, rate_card=8).status_code == 200
    r = admin.get("tax").json()["rows"][0]
    assert r["payload"]["taxAmount"] == 126 and r["payload"]["netAmount"] == 966 and "SRB's sum gives PKR 966" in r["questions"][0]
    assert admin.do("tax.test", bill_no=b).status_code == 409 and calls == []                                                          # practice sends nothing
    admin.client.post(f"/dash/{PECHS}/do/tax.save", headers=admin.h, json={
        "mode": "test", "rate_cash": 15, "rate_card": 8, "pos_id": "674", "name": "Urban Tandoor", "ntn": "1234567-8"})
    assert admin.do("tax.test", bill_no=b).status_code == 409 and calls == []                                                          # no SRB login yet
    monkeypatch.setenv("SRB_POS_USER", "u")
    monkeypatch.setenv("SRB_POS_PASS", "secret-pass")
    assert admin.do("tax.test", bill_no=b).status_code == 200
    assert calls[0]["transType"] == "Test" and calls[0]["ntn"] == "1234567"
    assert "secret-pass" not in str(list(db["tax_tests"].find())) + admin.get("tax").text
    assert "T1" not in admin.do("bill.print", bill_no=b).json()["print"]["html"]                                                       # a test number is no tax number
