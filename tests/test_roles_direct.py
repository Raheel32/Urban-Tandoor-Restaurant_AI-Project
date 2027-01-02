"""The roles with Customer Care, orders that go to the kitchen by themselves, and the question about points (docs/ROLES.md,
docs/ORDERS.md, docs/LOYALTY.md)."""
import pytest

from app import config, days, orders as svc, print_settings as pst, promos, staff as stf
from tests.test_chat_api import api, chat_with_biryani, llm, register                     # noqa: F401
from tests.test_chatbot_agent import call, say
from tests.test_dash import GULSHAN, PECHS, As, admin                                     # noqa: F401
from tests.test_loyalty import give

BIRYANI = [{"menu_id": "MENU001", "quantity": 1}]


def online(db, phone="0300 1234567", **kw):
    """An order a customer places in the app or on WhatsApp."""
    kw = {"order_type": "pickup", "customer_name": "Ali Khan", "phone": phone, "items": BIRYANI, **kw}
    return svc.create_order(db, branch=PECHS, source="chat", **kw)


def finish(db, no):
    for status in (svc.CONFIRMED, svc.READY, svc.COMPLETED):
        if svc.get_order(db, no)["status"] != status:
            svc.change_status(db, no, status, phone_confirmed=True)


@pytest.fixture()
def direct(monkeypatch):
    monkeypatch.setattr(config, "ORDER_KNOWN_DIRECT", True)


# ---------------------------------------------------------------- roles
def test_what_each_role_may_open(client, db):
    may = {r: {s: who.get(s).status_code == 200 for s in ("board", "bills", "chats", "complaints", "customers", "floor", "stock",
                                                          "reservations", "riders", "order-form", "reports")}
           for r in ("kitchen", "waiter", "host", "care", "manager") for who in [As(client, db, r)]}
    opens = {r: {s for s, ok in m.items() if ok} for r, m in may.items()}
    assert opens["kitchen"] == {"board", "stock"}
    assert opens["waiter"] == {"board", "bills", "floor", "order-form"}
    assert opens["host"] == {"floor", "reservations"}
    assert opens["care"] == {"board", "chats", "complaints", "customers", "reservations", "order-form"}
    assert opens["manager"] == set(may["manager"])
    assert not {"chats.reply", "complaints.manage"} & set(stf.role_permissions(db, "cashier"))


def test_customer_care_works_with_customers_but_not_with_money(client, db):
    care = As(client, db, "care")
    db["customers"].insert_one({"_id": "+923001234567", "name": "Ali Khan", "addresses": []})
    no = online(db)["order_no"]
    assert care.do("order.status", order_no=no, status="CONFIRMED").status_code == 409                # call this number first
    assert care.do("order.status", order_no=no, status="CONFIRMED", called=True).status_code == 200
    assert care.do("order.status", order_no=no, status="CANCELLED", reason="Customer called").status_code == 200
    assert care.do("customer.pin", phone="+923001234567", called=True).status_code == 200
    assert care.do("customer.delete", phone="+923001234567", sure=True).status_code == 403
    assert care.get("bills").status_code == 403 and "sales" not in care.get("home").json()


def test_the_waiter_makes_the_bill_and_the_cashier_takes_the_money(client, db):
    boss, waiter, cashier = As(client, db, "manager"), As(client, db, "waiter"), As(client, db, "cashier")
    boss.do("day.start", opening_float=1000)
    no = svc.create_order(db, branch=PECHS, source="staff", order_type="dine_in", table_no=3, customer_name="Table 3", items=BIRYANI)["order_no"]
    finish(db, no)
    bill = waiter.do("bill.create", order_no=no).json()["bill_no"]
    assert waiter.do("bill.print", bill_no=bill).status_code == 200
    to_pay = waiter.get("bill", bill_no=bill).json()["balance"]
    assert waiter.do("bill.pay", bill_no=bill, method="cash", amount=to_pay, received=to_pay).status_code == 403
    assert client.post(f"/bills/{bill}/payments", json={"method": "cash", "amount": to_pay}, headers=waiter.h).status_code == 403
    assert cashier.do("bill.pay", bill_no=bill, method="cash", amount=to_pay, received=to_pay).json()["paid"] is True


def test_the_kitchen_cannot_cancel(client, db):
    cook, no = As(client, db, "kitchen"), online(db)["order_no"]
    svc.change_status(db, no, svc.CONFIRMED, phone_confirmed=True)
    assert cook.do("order.status", order_no=no, status="CANCELLED", reason="x").status_code == 403
    assert cook.do("order.status", order_no=no, status="READY").status_code == 200


def test_saved_roles_change_once_and_keep_what_the_admin_chose(db):
    stf.ensure_roles(db)
    old = [p for p in stf.ALL if p not in ("payments.take", "customers.delete")]
    saved = {"cashier": ["orders.view", "bills.manage", "chats.reply", "complaints.manage", "reports.view"],
             "waiter": ["orders.view", "orders.accept", "bills.manage"], "kitchen": ["kitchen.update", "orders.cancel"]}
    for role, perms in saved.items():
        db[stf.ROLES].update_one({"_id": role}, {"$set": {"permissions": perms, "known": old}, "$unset": {"layout": ""}})
    db[stf.ROLES].delete_one({"_id": "care"})
    stf.ensure_roles(db)
    assert set(stf.role_permissions(db, "cashier")) == {"orders.view", "orders.accept", "bills.manage", "payments.take", "reports.view"}
    assert stf.role_permissions(db, "waiter") == ["orders.view", "bills.manage"]
    assert stf.role_permissions(db, "kitchen") == ["kitchen.update"]
    assert "chats.reply" in stf.role_permissions(db, "care")
    stf.set_role_permissions(db, "waiter", ["orders.view", "orders.accept", "payments.take"])         # the admin gives it back
    stf.ensure_roles(db)
    assert "orders.accept" in stf.role_permissions(db, "waiter") and "payments.take" in stf.role_permissions(db, "waiter")


# ---------------------------------------------------------------- straight to the kitchen
def test_known_customers_go_to_the_kitchen_and_new_numbers_wait(db, direct):
    first = online(db)
    assert first["status"] == svc.PENDING
    finish(db, first["order_no"])
    second = online(db)
    assert second["status"] == svc.CONFIRMED and second["status_history"][-1]["by"] == "system"
    assert online(db, phone="0333 7654321")["status"] == svc.PENDING
    pst.save(db, PECHS, {"direct_to_kitchen": False}, by="Asif")
    db["orders"].update_one({"_id": second["order_no"]}, {"$set": {"business_date": "2026-01-01"}})    # not "twice today"
    assert online(db)["status"] == svc.PENDING


def test_a_first_time_number_waits_even_without_the_call_check(db, direct, monkeypatch):
    monkeypatch.setattr(config, "ORDER_CALL_TO_CONFIRM", False)
    assert online(db)["status"] == svc.PENDING


def test_orders_before_start_day_go_when_the_day_starts(db, direct, monkeypatch):
    finish(db, online(db)["order_no"])
    monkeypatch.setattr(config, "REQUIRE_OPEN_DAY", True)
    known, stranger = online(db)["order_no"], online(db, phone="0333 7654321")["order_no"]
    assert svc.get_order(db, known)["status"] == svc.PENDING
    days.start_day(db, branch=PECHS, opening_float=1000)
    assert svc.get_order(db, known)["status"] == svc.CONFIRMED and svc.get_order(db, stranger)["status"] == svc.PENDING


def test_the_kitchen_screen_prints_it_once_by_itself(client, db, direct):
    finish(db, online(db)["order_no"])
    no = online(db)["order_no"]
    cook = As(client, db, "kitchen")
    assert cook.get("kitchen").json()["auto_print"] is True
    assert no[-5:] in cook.do("order.autoprint").json()["print"]["html"]
    assert "print" not in cook.do("order.autoprint").json()


def test_auto_print_is_on_until_somebody_switches_it_off(db):
    db["print_settings"].insert_one({"_id": PECHS, "auto_print_kitchen": False, "paper_mm": 58})       # saved with the old form
    assert pst.get(db, PECHS)["auto_print_kitchen"] is True and pst.get(db, PECHS)["paper_mm"] == 58
    assert pst.save(db, PECHS, {"auto_print_kitchen": False}, by="Asif")["auto_print_kitchen"] is False
    assert pst.get(db, GULSHAN)["auto_print_kitchen"] is True


# ---------------------------------------------------------------- "use your points?"
def review_turn(text):
    return [call(("review_order", {"order_type": "pickup"})), say(text)]


def test_the_ai_always_asks_about_points_before_placing(api, llm, db):                            # noqa: F811
    me = register(api)
    give(db, 300)
    sid, _ = chat_with_biryani(api, me)
    llm.script += review_turn("Order dekh lein. Place karoon?")                                    # the model forgot to ask
    out = api.post(f"/chat/{sid}/message", json={"text": "pickup, order kar do"}, headers=me).json()
    assert "Points use karein" in out["reply"]["text"] and "Rs 300" in out["reply"]["text"]
    assert [q["label"] for q in out["suggestions"]["quick_replies"]] == ["Points: Rs 300 off", "Aise hi place karo", "Kuch change karna hai"]
    llm.script += review_turn("Aap 300 points use kar sakte hain. Karein?")                        # it asked itself: not twice
    out = api.post(f"/chat/{sid}/message", json={"text": "summary dobara dikhao"}, headers=me).json()
    assert out["reply"]["text"] == "Aap 300 points use kar sakte hain. Karein?"


def test_no_points_no_question_and_a_code_is_asked_for_but_never_named(api, db):                   # noqa: F811
    me = register(api)
    sid, _ = chat_with_biryani(api, me)
    review = lambda: api.post(f"/chat/{sid}/checkout/review", json={"order_type": "pickup"}, headers=me).json()["review"]   # noqa: E731
    assert "ask_before_placing" not in review()
    promos.save(db, code="EID10", kind="percent", value=10, new=True, by="Asif")
    assert "promo code" in review()["ask_before_placing"] and "EID10" not in str(review())
    give(db, 300)
    assert "points" in review()["ask_before_placing"].lower()
