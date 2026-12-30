"""Supplier payments, the weekly schedule, gift cards and the monthly report for the owner."""
from datetime import timedelta
from pathlib import Path

import pytest

from app import bills as bil, giftcards as gft, inventory as inv, ownerreport as own, profit
from app.money import money
from chatbot.clock import now_pkt
from tests.test_dash import GULSHAN, PECHS, PIN, As, admin     # noqa: F401
from tests.test_money_matters import drawer, open_day     # noqa: F401
from tests.test_staff_orders_raast import new

NOW = now_pkt()
TODAY = NOW.date()
MONDAY = TODAY - timedelta(days=TODAY.weekday())
NEXT = MONDAY + timedelta(days=7)


# ---------------------------------------------------------------- suppliers
@pytest.fixture
def shop(db, admin):                                                     # noqa: F811
    s = db["suppliers"].find_one(sort=[("_id", 1)])
    s["item"] = db["branch_stock"].find_one({"branch_id": PECHS})["ingredient_id"]
    return s


def deliver(db, shop, value, days_ago=0, supplier=True, branch=PECHS):
    return inv.receive_delivery(db, branch=branch, supplier_id=shop["_id"] if supplier else None, by="x", now_fn=lambda: NOW - timedelta(days=days_ago),
                                lines=[{"ingredient_id": shop["item"], "qty": 1, "unit_cost": value}])["delivery_no"]


def owes(admin, shop, **q):                                              # noqa: F811
    return next(r for r in admin.get("suppliers", **q).json()["rows"] if r["id"] == shop["_id"])


def test_payments_pay_the_oldest_delivery_first(client, db, admin, open_day, shop):          # noqa: F811
    boss, me = As(client, db, "manager"), {"supplier_id": shop["_id"]}
    assert As(client, db, "cashier").get("suppliers").status_code == 403
    old, young = deliver(db, shop, 3000, 20), deliver(db, shop, 2000, 2)
    r = owes(boss, shop)
    assert (r["owed"], r["late"], r["days"]) == (5000, 0, None)                              # no days typed: nothing can be late
    assert boss.do("supplier.days", **me, days=15).status_code == 200
    r = owes(boss, shop)
    assert r["late"] == 3000 and [(o["no"], o["late"]) for o in r["open"]] == [(old, True), (young, False)]
    pay = {**me, "kind": "pay", "amount": 1000, "paid_from": "drawer", "key": "k1"}
    assert boss.do("supplier.add", **pay).status_code == 200 and drawer(db) == 4000
    assert boss.do("supplier.add", **pay).status_code == 200 and drawer(db) == 4000          # pressed twice
    r = owes(boss, shop)
    assert (r["owed"], r["late"], r["open"][0]["left"]) == (4000, 2000, 2000)
    assert boss.do("supplier.add", **me, kind="pay", amount=4001, paid_from="bank").status_code == 409      # more than is owed
    assert boss.do("supplier.add", **me, kind="credit", amount=500).status_code == 422                       # why?
    assert boss.do("supplier.add", **me, kind="credit", amount=500, note="1 kg returned").status_code == 200
    assert boss.do("supplier.add", **me, kind="charge", amount=700, note="Old debt from before").status_code == 200
    assert owes(boss, shop)["owed"] == 4200
    no = next(e["entry_no"] for e in owes(boss, shop)["entries"] if e["kind"] == "pay")
    assert boss.do("supplier.cancel", entry_no=no, reason="Typed twice").status_code == 200 and drawer(db) == 5000
    assert boss.do("supplier.cancel", entry_no=no, reason="Typed twice").status_code == 409 and drawer(db) == 5000
    assert owes(boss, shop)["owed"] == 5200
    assert owes(admin, shop, branch=GULSHAN)["owed"] == 0                                    # every branch pays its own


def test_cash_from_the_drawer_needs_a_manager_and_enough_cash(client, db, admin, open_day, shop):          # noqa: F811
    deliver(db, shop, 9000)
    db["staff_roles"].update_one({"_id": "cashier"}, {"$addToSet": {"permissions": "suppliers.pay"}})
    cashier, pay = As(client, db, "cashier"), {"supplier_id": shop["_id"], "kind": "pay", "amount": 100, "paid_from": "drawer"}
    assert cashier.do("supplier.add", **pay).status_code == 409
    assert cashier.do("supplier.add", **pay, manager="admin", manager_pin=PIN).status_code == 200
    assert admin.do("supplier.add", **{**pay, "amount": 6000}).status_code == 409             # the drawer holds less
    assert owes(admin, shop)["owed"] == 8900


def test_a_delivery_without_a_supplier_can_be_given_to_one(db, admin, shop):                 # noqa: F811
    no = deliver(db, shop, 800, supplier=False)
    assert [u["no"] for u in admin.get("suppliers").json()["unknown"]] == [no]
    assert admin.do("supplier.assign", delivery_no=no, supplier_id=shop["_id"]).status_code == 200
    assert admin.do("supplier.assign", delivery_no=no, supplier_id=shop["_id"]).status_code == 409
    assert owes(admin, shop)["owed"] == 800 and admin.get("suppliers").json()["unknown"] == []


def test_paying_a_supplier_is_not_an_expense(db, admin, open_day, shop):                     # noqa: F811
    deliver(db, shop, 800)
    admin.do("supplier.add", supplier_id=shop["_id"], kind="pay", amount=800, paid_from="bank")
    p = profit.month(db, PECHS, None, NOW)
    assert p["expenses_total"] == 0 and p["profit"] == 0


@pytest.mark.parametrize("bad", [{"amount": 0}, {"amount": "nan"}, {"amount": -1}, {"date": "2099-01-01"}, {"paid_from": "pocket"}, {"kind": "gift"}, {"supplier_id": "?"}])
def test_supplier_mistakes(db, admin, open_day, shop, bad):                                  # noqa: F811
    deliver(db, shop, 800)
    assert admin.do("supplier.add", **{"supplier_id": shop["_id"], "kind": "pay", "amount": 100, "paid_from": "bank", **bad}).status_code >= 400
    assert db["supplier_entries"].count_documents({}) == 0


# ---------------------------------------------------------------- schedule
@pytest.fixture
def waiter(client, db, admin):                                           # noqa: F811
    who = As(client, db, "waiter")
    who.name = db["staff_users"].find_one({"role": "waiter"})["_id"]
    return who


def plan(who, name, day, *slots, **x):
    return who.do("schedule.save", username=name, date=day.isoformat(), slots=[{"start": a, "end": b} for a, b in slots], **{k: v for k, v in x.items() if k != "branch"})


def day_of(admin, name, day):                                            # noqa: F811
    return next(r for r in admin.get("schedule", start=day.isoformat()).json()["rows"] if r["username"] == name)


def test_only_admins_change_the_schedule_and_everybody_sees_their_own(client, db, admin, waiter):          # noqa: F811
    boss = As(client, db, "manager")
    assert plan(boss, waiter.name, TODAY, ("16:00", "00:00")).status_code == 403
    assert boss.get("schedule").json()["can_edit"] is False and waiter.get("schedule").status_code == 403
    assert plan(admin, waiter.name, TODAY, ("16:00", "00:00")).status_code == 200
    r = day_of(admin, waiter.name, TODAY)
    assert r["minutes"] == 480 and r["days"][TODAY.isoformat()]["slots"][0]["end"] == "00:00"
    mine = waiter.get("home").json()["me"]["shifts"]
    assert [(m["date"], m["slots"][0]["start"]) for m in mine] == [(TODAY.isoformat(), "16:00")]
    assert plan(admin, waiter.name, TODAY).status_code == 200 and db["schedule"].count_documents({}) == 0        # empty again


def test_nobody_is_at_two_places(db, admin, waiter):                                         # noqa: F811
    assert plan(admin, waiter.name, NEXT, ("18:00", "02:00")).status_code == 200
    assert plan(admin, waiter.name, NEXT + timedelta(days=1), ("01:00", "09:00")).status_code == 409             # the night before
    assert plan(admin, waiter.name, NEXT + timedelta(days=1), ("02:00", "09:00")).status_code == 200
    r = admin.client.post(f"/dash/{GULSHAN}/do/schedule.save", headers=admin.h, json={"username": waiter.name, "date": NEXT.isoformat(), "slots": [{"start": "20:00", "end": "23:00"}]})
    assert r.status_code == 409 and "already works" in r.json()["detail"]
    assert plan(admin, waiter.name, NEXT, ("10:00", "15:00"), ("14:00", "20:00")).status_code == 422
    assert plan(admin, waiter.name, NEXT, ("10:00", "14:00"), ("18:00", "22:00")).status_code == 200


@pytest.mark.parametrize("slot", [("", "10:00"), ("10:00", "10:00"), ("25:00", "10:00"), ("10:00", "09:00")])
def test_schedule_mistakes(db, admin, waiter, slot):                                         # noqa: F811
    assert plan(admin, waiter.name, NEXT, slot).status_code == 422
    assert plan(admin, "nobody", NEXT, ("10:00", "12:00")).status_code == 404
    assert plan(admin, waiter.name, TODAY - timedelta(days=30), ("10:00", "12:00")).status_code == 422


def test_ready_shifts_and_copying_a_week(db, admin, waiter):                                 # noqa: F811
    assert admin.do("schedule.shifts", shifts=[{"name": "Evening", "start": "17:00", "end": "01:00"}]).status_code == 200
    assert admin.do("schedule.shifts", shifts=[{"name": "A1", "start": "17:00", "end": "01:00"}, {"name": "a1", "start": "1:00", "end": "2:00"}]).status_code == 422
    assert admin.get("schedule").json()["shifts"][0]["name"] == "Evening"
    plan(admin, waiter.name, NEXT, ("17:00", "01:00"))
    plan(admin, waiter.name, NEXT + timedelta(days=2), off=True)
    week = NEXT + timedelta(days=7)
    plan(admin, waiter.name, week, ("09:00", "12:00"))
    assert "1 days copied" in admin.do("schedule.copy", start=week.isoformat()).json()["message"]                # the planned day stays
    r = day_of(admin, waiter.name, week)
    assert r["days"][week.isoformat()]["slots"][0]["start"] == "09:00" and r["days"][(week + timedelta(days=2)).isoformat()]["off"]
    assert "Nothing to copy" in admin.do("schedule.copy", start=week.isoformat()).json()["message"]


# ---------------------------------------------------------------- gift cards
def sell(who, **x):
    return who.do("gift.sell", **{"value": 1000, "method": "cash", "buyer": "Hina", "for_name": "Ali", **x})


def gift(db):
    return db["gift_cards"].find_one({"status": "ACTIVE"})


def test_a_gift_card_from_the_counter_to_the_bill_and_back(client, db, admin, open_day):     # noqa: F811
    cashier = As(client, db, "cashier")
    assert As(client, db, "waiter").do("gift.sell", value=1000, method="cash").status_code == 403
    r = sell(cashier).json()
    code = r["card"]["code"]
    assert drawer(db) == 6000 and code in r["text"]
    assert code not in str(gift(db)) and code.replace("-", "") not in str(gift(db))          # only its hash is kept
    assert code not in cashier.get("gift-cards").text and code not in str(list(db["activity_log"].find()))
    assert profit.month(db, PECHS, None, now_pkt())["sales"] == 0                            # sold is not a sale yet
    bill = new(cashier, pay=True).json()["bill_no"]                                          # PKR 840
    assert "1,000 left" in cashier.do("gift.check", code=code.lower().replace("-", " ")).json()["message"]
    assert cashier.do("bill.pay", bill_no=bill, method="gift").status_code == 422            # only with a code
    assert cashier.do("bill.gift", bill_no=bill, code="GIFT-AAAA-BBBB-CCCC").status_code == 404
    assert cashier.do("bill.gift", bill_no=bill, code=code).json()["paid"] is True
    assert gift(db)["balance"] == 160 and drawer(db) == 6000                                 # no cash moved
    assert profit.month(db, PECHS, None, now_pkt())["sales"] == 840
    assert admin.do("bill.void", bill_no=bill, reason="Wrong order billed").status_code == 200
    assert gift(db)["balance"] == 1000 and drawer(db) == 6000
    assert [m["kind"] for m in gift(db)["moves"]] == ["use", "back"]


def test_a_small_card_pays_a_part_and_the_rest_is_cash(db, admin, open_day):                 # noqa: F811
    code = sell(admin, value=500).json()["card"]["code"]
    bill = new(admin, pay=True).json()["bill_no"]
    assert admin.do("bill.gift", bill_no=bill, code=code).json()["paid"] is False
    assert admin.do("bill.gift", bill_no=bill, code=code).status_code == 409                 # empty
    assert admin.do("bill.pay", bill_no=bill, method="cash").json()["paid"] is True
    assert drawer(db) == 5000 + 500 + 340
    d = admin.get("day").json()
    assert d["totals"]["gift"] == 500
    assert "Gift card" in admin.do("bill.print", bill_no=bill).json()["print"]["html"]


def test_a_card_is_never_used_twice(db, admin, open_day, monkeypatch):                       # noqa: F811
    code = sell(admin, value=840).json()["card"]["code"]
    one, two = (new(admin, pay=True, name=f"Guest {n}", key=f"key-{n}").json()["bill_no"] for n in ("A", "B"))
    stale = gft.find(db, code)
    gft.pay(db, one, code, by="x")
    monkeypatch.setattr(gft, "find", lambda db, code: stale)                                 # a second till that saw the full card a moment ago
    with pytest.raises(gft.GiftCardError):
        gft.pay(db, two, code, by="x")
    assert gift(db)["balance"] == 0 and bil.get_bill(db, two)["paid"] == 0


def test_when_the_bill_refuses_the_card_keeps_its_money(db, admin, open_day, monkeypatch):    # noqa: F811
    code = sell(admin).json()["card"]["code"]
    bill = new(admin, pay=True).json()["bill_no"]

    def broken(*a, **k):
        raise bil.BillError("just changed")
    monkeypatch.setattr(bil, "record_payment", broken)
    assert admin.do("bill.gift", bill_no=bill, code=code).status_code == 422
    assert gift(db)["balance"] == 1000


def test_a_lost_code_and_a_mistake_need_a_manager(client, db, admin, open_day):              # noqa: F811
    cashier = As(client, db, "cashier")
    old = sell(cashier).json()["card"]
    no = old["card_no"]
    assert cashier.do("gift.code", card_no=no).status_code == 409
    fresh = cashier.do("gift.code", card_no=no, manager="admin", manager_pin=PIN).json()["card"]["code"]
    assert cashier.do("gift.check", code=old["code"]).status_code == 404 and cashier.do("gift.check", code=fresh).status_code == 200
    assert cashier.do("gift.cancel", card_no=no, reason="Typed wrong").status_code == 409
    assert cashier.do("gift.cancel", card_no=no, reason="Typed wrong", manager="admin", manager_pin=PIN).status_code == 200
    assert drawer(db) == 5000 and cashier.do("gift.check", code=fresh).status_code == 404
    used = sell(cashier).json()["card"]
    admin.do("bill.gift", bill_no=new(admin, pay=True).json()["bill_no"], code=used["code"])
    assert admin.do("gift.cancel", card_no=used["card_no"], reason="Too late").status_code == 409


def test_a_card_stays_good_when_the_drawer_cannot_pay_it_back(db, admin, open_day):          # noqa: F811
    no = sell(admin, value=2000).json()["card"]["card_no"]
    admin.do("day.move", kind="OUT", amount=6500, reason="To the bank")
    assert admin.do("gift.cancel", card_no=no, reason="Changed mind").status_code == 409
    assert gift(db)["balance"] == 2000


@pytest.mark.parametrize("bad", [{"value": 100}, {"value": 99999}, {"value": 750.5}, {"value": "nan"}, {"method": "foodpanda"}, {"method": "gift"}])
def test_gift_card_mistakes(db, admin, open_day, bad):                                       # noqa: F811
    assert sell(admin, **bad).status_code == 422 and db["gift_cards"].count_documents({}) == 0 and drawer(db) == 5000


def test_no_gift_card_without_an_open_day(db, admin):                                        # noqa: F811
    assert sell(admin).status_code >= 400 and db["gift_cards"].count_documents({}) == 0


# ---------------------------------------------------------------- monthly report
def test_the_monthly_report_is_for_admins_and_adds_up(client, db, admin, open_day, shop):    # noqa: F811
    assert As(client, db, "manager").get("monthly-report").status_code == 403
    bill = new(admin, pay=True).json()
    admin.do("bill.pay", bill_no=bill["bill_no"], method="cash")
    admin.do("expense.add", category="Rent", amount=100, paid_from="bank")
    deliver(db, shop, 800)
    sell(admin, value=600)
    month = now_pkt().date().isoformat()[:7]
    r = own.build(db, month, now_pkt())
    assert (r["sales"], r["owed"], r["gift_left"], r["gift_sold"], r["bills"]) == (840, 800, 600, 600, 1)
    assert money(r["profit"]) == sum(money(b["profit"]) for b in r["branches"])
    page = admin.get("monthly-report", month=month).json()["html"]
    assert "PKR 840" in page and "PKR 800" in page and "<script" not in page
    assert admin.get("monthly-report").json()["month"] < month                               # normally the month that ended
    assert admin.get("monthly-report", month="2099-01").status_code >= 400


def test_the_email_job_prints_nothing_private(db, admin, open_day, monkeypatch, capsys):      # noqa: F811
    import pymongo
    sent = []
    for k, v in {"REPORT_GMAIL_USER": "me@gmail.com", "REPORT_GMAIL_APP_PASSWORD": "abcd efgh", "REPORT_TO": "owner@example.com, bad", "MONGODB_URI": "mongodb://secret-host",
                 "REPORT_MONTH": now_pkt().date().isoformat()[:7]}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(pymongo, "MongoClient", lambda *a, **k: {"urban_tandoor": db})
    monkeypatch.delenv("MONGODB_DB", raising=False)

    class Smtp:
        def __init__(self, host, port, **k): sent.append((host, port))
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def login(self, u, p): sent.append((u, p))
        def send_message(self, m): sent.append(m)
    monkeypatch.setattr(own.smtplib, "SMTP_SSL", Smtp)
    assert own.main() == 0
    assert sent[1] == ("me@gmail.com", "abcdefgh") and sent[2]["To"] == "owner@example.com"
    assert "Sales" in sent[2].get_body(("html",)).get_content()

    def refuse(self, u, p):
        raise OSError("535 abcdefgh owner@example.com secret-host")
    monkeypatch.setattr(Smtp, "login", refuse)
    assert own.main() == 1
    said = "".join(capsys.readouterr())
    assert not any(x in said for x in ("abcd", "owner@", "secret-host", "PKR")) and "OSError" in said


def test_the_email_job_only_reads(db, admin, open_day):                                       # noqa: F811
    before = {n: db[n].count_documents({}) for n in db.list_collection_names()}
    own.page(own.build(db, None, now_pkt()))
    assert before == {n: db[n].count_documents({}) for n in db.list_collection_names()}
    text = Path(".github/workflows/monthly-report.yml").read_text(encoding="utf-8")
    assert "pull_request" not in text and "secrets.BACKUP_MONGODB_URI" in text
