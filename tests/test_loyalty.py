"""Loyalty points (app/loyalty.py): earning, the 10th-order bonus, using points at checkout, on WhatsApp and on a bill, and
giving them back. The balance must always equal the sum of the history."""
import pytest

from app import bills, config, customers, loyalty, orders, riders, staff
from tests.staffkit import go, open_staff_app
from tests.test_chat_api import api, chat_with_biryani, llm, register          # noqa: F401
from tests.test_whatsapp import NUMBER, fake, payload, post, sent, tap, text   # noqa: F401
from tests.test_chatbot_agent import call, say

PHONE, BRANCH = "+923001234567", "UTG-KHI-001"


def order(db, account=PHONE, qty=2, **kw):
    return orders.create_order(db, branch="PECHS", order_type="pickup", customer_name="Ali Khan", phone="0300 1234567",
                               items=[{"menu_id": "MENU001", "quantity": qty}], account=account, **kw)


def finish(db, no):
    for status in ("CONFIRMED", "READY", "COMPLETED"):
        orders.change_status(db, no, status, phone_confirmed=True)
    return db.orders.find_one({"_id": no})


def give(db, points, phone=PHONE, count=0):
    db.loyalty.insert_one({"_id": phone, "name": "Ali Khan", "points": points, "earned": points, "used": 0, "orders": count})
    db.loyalty_log.insert_one({"phone": phone, "kind": "earn", "points": points, "at": "2026-01-01T00:00:00+05:00", "by": "test"})


def balance(db, phone=PHONE):
    """The balance, after checking that the history adds up to it."""
    have = db.loyalty.find_one({"_id": phone})["points"]
    assert have == sum(h["points"] for h in db.loyalty_log.find({"phone": phone}))
    return have


# ------------------------------------------------------------------ earning
def test_completed_order_earns_once_and_guests_earn_nothing(db):
    no = order(db)["order_no"]
    assert loyalty.balance(db, PHONE) == 0                                # not before it is completed
    assert finish(db, no)["points_earned"] == 84
    loyalty.settle(db, no)
    loyalty.settle(db, no)
    assert balance(db) == 84
    finish(db, order(db, account=None)["order_no"])
    assert db.loyalty.count_documents({}) == 1


def test_every_tenth_order_gives_a_bonus_and_small_orders_do_not_count(db):
    give(db, 0, count=8)
    finish(db, order(db)["order_no"])
    assert loyalty.customer_view(db, PHONE)["orders_to_bonus"] == 1
    finish(db, order(db, qty=1)["order_no"])                              # PKR 420: below the minimum
    assert loyalty.customer_view(db, PHONE)["orders_to_bonus"] == 1
    no = order(db)["order_no"]
    finish(db, no)
    assert balance(db) == 84 + 42 + 84 + 200
    assert loyalty.order_view(db, orders.get_order(db, no)) == {"used": 0, "earned": 84, "bonus": 200}
    assert loyalty.customer_view(db, PHONE)["orders_to_bonus"] == 10


def test_a_discount_and_a_void_change_what_was_earned(db):
    no = finish(db, order(db)["order_no"])["_id"]
    bill = bills.create_bill(db, order_nos=[no])
    bills.apply_discount(db, bill["bill_no"], kind="percent", value=50, reason="Regular guest", approved_by="Boss")
    assert balance(db) == 42
    bills.void_bill(db, bill["bill_no"], reason="Wrong order", approved_by="Boss")
    assert balance(db) == 0                                              # nothing is paid for now
    bills.create_bill(db, order_nos=[no])
    assert balance(db) == 84


def test_switched_off_nobody_earns_or_uses(db):
    give(db, 500)
    loyalty.set_on(db, False, by="boss")
    finish(db, order(db)["order_no"])
    assert balance(db) == 500 and loyalty.usable(db, PHONE, 1000) == 0
    loyalty.set_on(db, True, by="boss")
    assert loyalty.usable(db, PHONE, 1000) == 500


# ------------------------------------------------------------------ using
def test_how_many_points_can_be_used(db):
    give(db, 99)
    assert loyalty.usable(db, PHONE, 840) == 0                            # from 100 points
    db.loyalty.update_one({"_id": PHONE}, {"$set": {"points": 1000}})
    assert loyalty.usable(db, PHONE, 840) == 420                          # at most half the food
    assert loyalty.usable(db, None, 840) == 0


def test_points_at_checkout_lower_the_order_the_bill_and_the_riders_cash(db):
    give(db, 300)
    o = order(db, points=300)
    assert o["total_pkr"] == 540 and o["subtotal_pkr"] == 840 and balance(db) == 0
    assert riders.due(db, db.orders.find_one({"_id": o["order_no"]})) == 540
    bill = bills.create_bill(db, order_nos=[o["order_no"]])
    assert bill["total"] == 540 and bill["points"] == 300 and "Points used" in bills.receipt_text(bill)
    assert bills.customer_receipt(bill)["points_pkr"] == 300
    with pytest.raises(bills.BillError, match="already paid with points"):
        db.bills.update_one({"_id": bill["bill_no"]}, {"$set": {"points_orders": 420}})
        bills.apply_discount(db, bill["bill_no"], kind="percent", value=50, reason="Regular", approved_by="Boss")
    db.bills.update_one({"_id": bill["bill_no"]}, {"$set": {"points_orders": 300}})
    finish(db, o["order_no"])
    assert balance(db) == 54                                             # earned on what was paid, not on the points


def test_points_come_back_when_the_order_is_cancelled_or_not_saved(db, monkeypatch):
    give(db, 300)
    no = order(db, points=300)["order_no"]
    orders.change_status(db, no, "CANCELLED", reason="Customer called")
    assert balance(db) == 300
    monkeypatch.setattr(orders, "_insert_with_number", lambda *a: (_ for _ in ()).throw(RuntimeError("down")))
    with pytest.raises(RuntimeError):
        order(db, points=300)
    assert balance(db) == 300


def test_the_same_points_cannot_be_used_twice(db):
    give(db, 300)
    assert order(db, points=300, client_key="k1")["order_no"] == order(db, points=300, client_key="k1")["order_no"]
    with pytest.raises(orders.OrderError, match="points balance has changed"):
        order(db, points=300)
    with pytest.raises(loyalty.LoyaltyError):
        loyalty.take(db, PHONE, 1)
    assert balance(db) == 0 and db.orders.count_documents({}) == 1


# ------------------------------------------------------------------ the app
def test_app_checkout_switch(api, db):                                    # noqa: F811
    me = register(api)
    give(db, 300)
    sid, _ = chat_with_biryani(api, me)
    first = api.post(f"/chat/{sid}/checkout/review", json={"order_type": "pickup"}, headers=me).json()
    assert first["review"]["points"] == {"balance": 300, "used": 0, "can_use": 300, "will_earn": 84}
    assert {"label": "Points: Rs 300 off", "action": "points", "value": "yes"} in first["suggestions"]["quick_replies"]
    on = api.post(f"/chat/{sid}/checkout/points", json={"use": True}, headers=me).json()
    assert on["review"]["total_pkr"] == 540 and on["card"]["points_used"] == 300
    old = api.post(f"/chat/{sid}/checkout/place", json={"token": first["token"]}, headers=me)
    assert old.status_code == 409                                         # only the total they saw last can be confirmed
    off = api.post(f"/chat/{sid}/checkout/points", json={"use": False}, headers=me).json()
    assert off["review"]["total_pkr"] == 840
    on = api.post(f"/chat/{sid}/checkout/points", json={"use": True}, headers=me).json()
    placed = api.post(f"/chat/{sid}/checkout/place", json={"token": on["token"]}, headers=me).json()["order"]
    assert placed["total_pkr"] == 540 and placed["points"] == {"used": 300, "earned": None, "bonus": 0}
    finish(db, placed["order_no"])
    card = api.get("/customer/me", headers=me).json()["loyalty"]
    assert card["points"] == 54 and [h["kind"] for h in card["history"]][:2] == ["earn", "use"]
    assert api.get("/chat/settings").json()["loyalty"]["enabled"] is True


def test_points_need_a_login_and_balance_spent_meanwhile_is_refused(api, db):    # noqa: F811
    give(db, 300)
    sid, _ = chat_with_biryani(api)
    guest = {"order_type": "pickup", "name": "Ali Khan", "phone": "0300 1234567", "use_points": True}
    r = api.post(f"/chat/{sid}/checkout/review", json=guest).json()["review"]
    assert r["total_pkr"] == 840 and "points" not in r                    # typing somebody's number gives no points
    assert api.post(f"/chat/{sid}/checkout/points", json={"use": True}).status_code == 401
    me = register(api)
    loyalty.proved_on_whatsapp(db, PHONE)
    sid, _ = chat_with_biryani(api, me)
    seen = api.post(f"/chat/{sid}/checkout/review", json={"order_type": "pickup", "use_points": True}, headers=me).json()
    order(db, points=300)                                                 # another phone was faster
    r = api.post(f"/chat/{sid}/checkout/place", json={"token": seen["token"]}, headers=me)
    assert r.status_code == 409 and "points balance has changed" in r.json()["detail"]
    assert balance(db) == 0


def test_whatsapp_points_wait_for_a_whatsapp_message_after_a_new_sign_up(api, llm, db, fake):    # noqa: F811
    """The app cannot check who owns a number: a stranger who signs up with it must not get the points."""
    give(db, 300)
    me = register(api)
    sid, _ = chat_with_biryani(api, me)
    r = api.post(f"/chat/{sid}/checkout/review", json={"order_type": "pickup", "use_points": True}, headers=me).json()["review"]
    assert r["total_pkr"] == 840 and r["points"]["can_use"] == 0
    card = api.get("/customer/me", headers=me).json()["loyalty"]
    assert card["locked"] is True and card["history"] == []
    llm.script.append(say("Assalam o alaikum!"))
    post(api, payload(text("Hi", mid="w1")))
    assert api.get("/customer/me", headers=me).json()["loyalty"]["locked"] is False
    assert loyalty.usable(db, PHONE, 840) == 300


def test_deleting_the_account_deletes_the_points(api, db):                # noqa: F811
    register(api)
    finish(db, order(db)["order_no"])
    customers.forget(db, PHONE, "4826")
    assert db.loyalty.count_documents({}) == db.loyalty_log.count_documents({}) == 0


# ------------------------------------------------------------------ WhatsApp and the AI
def test_whatsapp_points_button(api, llm, db, fake):                      # noqa: F811
    give(db, 300)
    llm.script += [call(("set_branch", {"branch": "PECHS"}), ("add_to_cart", {"menu_id": "MENU001", "quantity": 2})),
                   say("2 Chicken Biryani add ho gayi."),
                   call(("review_order", {"order_type": "pickup"})), say("Apna order check kar lein."),
                   call(("place_order", {})), say("Order place ho gaya!")]
    post(api, payload(text("2 chicken biryani PECHS se", mid="w1")))
    post(api, payload(text("pickup, order kar do", mid="w2")))
    buttons = [b["reply"] for b in sent(fake)[-1]["interactive"]["action"]["buttons"]]
    assert "points|yes" in [b["id"] for b in buttons] and all(len(b["title"]) <= 20 for b in buttons)
    post(api, payload(tap("points|yes", "Points: Rs 300 off")))
    body = sent(fake)[-1]["interactive"]["body"]["text"]
    assert "Points: -Rs 300" in body and "Total: Rs 540" in body
    post(api, payload(tap("send|Haan, place karo", "Haan, place karo")))
    o = db.orders.find_one({})
    assert o["points"] == {"phone": PHONE, "used": 300} and o["total_pkr"] == 540
    assert balance(db) == 0


# ------------------------------------------------------------------ staff: points on the bill
def dine_in_bill(db):
    no = order(db, account=None)["order_no"]
    finish(db, no)
    return bills.create_bill(db, order_nos=[no])


def test_staff_add_a_member_and_use_points_on_a_bill(db):
    give(db, 300)
    db.loyalty.update_one({"_id": PHONE}, {"$set": {"name": "Hina Raza"}})
    no = dine_in_bill(db)["bill_no"]
    with pytest.raises(loyalty.LoyaltyError, match="Add the customer"):
        loyalty.use_on_bill(db, no, PHONE, by="sana")
    with pytest.raises(loyalty.LoyaltyError, match="No customer account"):
        loyalty.link_bill(db, no, "0321 7654321", by="sana")
    loyalty.link_bill(db, no, "0300 1234567", by="sana")
    assert db.loyalty.find_one({"_id": PHONE})["name"] == "Hina Raza"     # not the name on the table's order
    assert balance(db) == 384                                            # the finished meal earned its points
    with pytest.raises(loyalty.LoyaltyError):
        loyalty.link_bill(db, no, "0300 1234567", by="sana")
    assert loyalty.usable_on_bill(db, bills.get_bill(db, no), PHONE) == 300      # not the 84 this same bill just gave
    b = loyalty.use_on_bill(db, no, PHONE, 200, by="sana")
    assert b["total"] == 640 and balance(db) == 300 + 64 - 200
    with pytest.raises(bills.BillError, match="already used"):
        loyalty.use_on_bill(db, no, PHONE, 100, by="sana")
    assert balance(db) == 164
    assert loyalty.remove_from_bill(db, no, by="sana")["total"] == 840 and balance(db) == 384
    loyalty.use_on_bill(db, no, PHONE, by="sana")
    bills.void_bill(db, no, reason="Wrong order", approved_by="Boss")
    assert balance(db) == 300


def test_staff_screens(db, monkeypatch):
    give(db, 300)
    no = dine_in_bill(db)["bill_no"]
    at = open_staff_app(monkeypatch, db, username="boss", name="Boss", role="manager")
    at = go(at, "Bills")
    at.text_input(key=f"{no}_pts_phone").set_value("0300 1234567").run()
    at.button(key=f"{no}_pts_add").click().run()
    assert not at.exception and any("added to" in s.value for s in at.success)
    at.number_input(key=f"{no}_pts_n").set_value(200).run()
    at.button(key=f"{no}_pts_use_{PHONE}").click().run()
    assert not at.exception and bills.get_bill(db, no)["total"] == 640
    at = go(at, "Loyalty")
    assert not at.exception and {m.label: m.value for m in at.metric}["Members"] == "1"
    at.text_input(key="loy_phone").set_value("0300 1234567").run()
    assert not at.exception and len(at.dataframe) == 2
    at.toggle(key="loy_on").set_value(False).run()
    assert not at.exception and loyalty.is_on(db) is False


def test_only_managers_see_the_loyalty_screen(db):
    staff.ensure_roles(db)
    assert "loyalty.view" in staff.role_permissions(db, "manager")
    assert "loyalty.view" not in staff.role_permissions(db, "cashier")
    assert config.LOYALTY_MAX_PERCENT <= 90
