"""Extra order details from the chat: nearest landmark and rider instructions (delivery), pickup time, and how the
customer pays (cash / card / online transfer, with the transfer checked before the food leaves)."""
from tests.staffkit import go, screens
from datetime import datetime, timedelta

import pytest

from app import activity, config
from app import orders as svc
from chatbot.agent import ChatAgent
from chatbot.clock import PKT
from chatbot.tools import ToolBox
from tests.staffkit import PIN, make_user, open_staff_app
from tests.test_chatbot_agent import ScriptedLLM, call, say

T0 = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)
ADDRESS = "House 12, Street 4, Block 6, PECHS, Karachi"


@pytest.fixture(autouse=True)
def _no_delivery_areas(db):
    """These tests are about the extra details, not the fee: run them without delivery areas (tests/test_delivery.py)."""
    db["delivery_zones"].delete_many({})


def at(minutes=0):
    return lambda: T0 + timedelta(minutes=minutes)


def order(db, kind="delivery", minutes=0, **extra):
    base = dict(branch="PECHS", order_type=kind, customer_name="Ali Khan", phone="03001234567",
                items=[{"menu_id": "MENU001", "quantity": 1}], now_fn=at(minutes))
    if kind == "delivery":
        base["address"] = ADDRESS
    return svc.create_order(db, **{**base, **extra})


def test_landmark_and_rider_instructions(db):
    o = order(db, landmark="  near Agha's   Supermarket ", delivery_instructions="Call at the gate")
    assert o["delivery"] == {"address": ADDRESS, "landmark": "near Agha's Supermarket", "instructions": "Call at the gate"}
    view = svc.customer_view(o)
    assert view["landmark"] == "near Agha's Supermarket" and view["delivery_instructions"] == "Call at the gate"
    none = order(db, landmark="no landmark", delivery_instructions="none", minutes=1)
    assert none["delivery"]["landmark"] is None and none["delivery"]["instructions"] is None   # optional
    assert "landmark" not in svc.customer_view(none)
    pickup = order(db, kind="pickup", landmark="ignored", minutes=2)                    # only for delivery
    assert "delivery" not in pickup


def test_pickup_time(db):
    assert order(db, kind="pickup")["pickup_at"] is None                               # as soon as it is ready
    assert order(db, kind="pickup", pickup_time="asap")["pickup_at"] is None
    later = order(db, kind="pickup", pickup_time="7:30 pm")
    assert later["pickup_at"] == "2026-11-17T19:30+05:00" and svc.customer_view(later)["pickup_time"] == "19:30"
    assert order(db, kind="pickup", pickup_time="18.15")["pickup_at"] == "2026-11-17T18:15+05:00"
    assert order(db, kind="pickup", pickup_time="1am")["pickup_at"] == "2026-11-18T01:00+05:00"   # after midnight
    with pytest.raises(svc.OrderError, match="at least 20 minutes"):
        order(db, kind="pickup", pickup_time="15:10")
    with pytest.raises(svc.OrderError, match="up to 12 hours ahead"):
        order(db, kind="pickup", pickup_time="14:00")                                  # 14:00 tomorrow = 23 h away
    with pytest.raises(svc.OrderError, match="like 19:30"):
        order(db, kind="pickup", pickup_time="dinner time")
    assert order(db, kind="delivery", pickup_time="19:30")["pickup_at"] is None         # only for pickup


def test_payment_choice(db, monkeypatch):
    cash = order(db)
    assert cash["payment"] == {"status": "unpaid", "method": "Cash on delivery", "choice": "cash"}   # the default
    card = order(db, payment="Card", minutes=1)
    assert card["payment"]["method"] == "Card on delivery (the rider brings a card machine)"
    online = order(db, kind="pickup", payment="JazzCash", minutes=2)
    assert online["payment"]["choice"] == "online" and online["payment"]["method"] == "Online transfer before pickup"
    assert online["payment"]["transfer"] == {"received_by": None, "received_at": None}
    with pytest.raises(svc.OrderError, match="Unknown payment choice 'bitcoin'"):
        order(db, payment="bitcoin")
    monkeypatch.setattr(config, "PAYMENT_CHOICES", ["cash"])
    with pytest.raises(svc.OrderError, match="Card payment is not available. Choose one of: cash"):
        order(db, payment="card")


def test_online_transfer_must_arrive_before_the_food_leaves(db, monkeypatch):
    o = order(db, payment="online")
    view = svc.customer_view(o)
    assert view["transfer_details"] == "The restaurant will call you with the account details for the transfer."
    monkeypatch.setattr(config, "PAYMENT_ONLINE_DETAILS", "JazzCash 0300 1112223 (Urban Tandoor)")
    assert "send PKR 420 to: JazzCash 0300 1112223 (Urban Tandoor) and use ORD-" in svc.customer_view(o)["transfer_details"]
    no = o["order_no"]
    svc.change_status(db, no, svc.CONFIRMED, phone_confirmed=True, now_fn=at(1))   # cooking may start
    svc.change_status(db, no, svc.READY, now_fn=at(15))
    with pytest.raises(svc.OrderError, match="check that the money arrived") as exc:
        svc.change_status(db, no, svc.OUT_FOR_DELIVERY, now_fn=at(16))
    assert exc.value.status == 409
    done = svc.confirm_transfer(db, no, by="Sana Khan", now_fn=at(17))
    assert done["payment"]["transfer"]["received_by"] == "Sana Khan" and "transfer_details" not in svc.customer_view(done)
    svc.change_status(db, no, svc.OUT_FOR_DELIVERY, now_fn=at(18))
    assert activity.search(db, action="order.transfer")[0]["detail"] == "Online transfer received (PKR 420)"
    with pytest.raises(svc.OrderError, match="not paid by online transfer"):
        svc.confirm_transfer(db, order(db, minutes=5)["order_no"])
    pickup = order(db, kind="pickup", payment="online", minutes=6)["order_no"]
    for status in (svc.CONFIRMED, svc.READY):
        svc.change_status(db, pickup, status, phone_confirmed=True, now_fn=at(20))
    with pytest.raises(svc.OrderError, match="Transfer received"):
        svc.change_status(db, pickup, svc.COMPLETED, now_fn=at(30))                 # handing over counts too


def test_the_chat_review_shows_the_extras(db):
    tb = ToolBox(db, now_fn=at())
    agent = ChatAgent(ScriptedLLM([
        call(("set_branch", {"branch": "PECHS"}), ("add_to_cart", {"menu_id": "MENU001"}),
             ("review_order", {"order_type": "delivery", "customer_name": "Ali", "phone": "03001234567",
                               "address": ADDRESS, "landmark": "near Agha's", "delivery_instructions": "ring twice",
                               "payment": "online"})),
        say("Shall I place this order?"), call(("place_order", {})), say("Placed!")]), tb, now_fn=at())
    agent.chat("Delivery please")
    log = agent.chat("yes").tool_log
    placed = log[-1]["result"]["order"]
    assert placed["landmark"] == "near Agha's" and placed["delivery_instructions"] == "ring twice"
    assert "account details" in placed["transfer_details"]
    assert "Offer only: cash, card" in agent.system_prompt() and "online transfer" in agent.system_prompt()


def test_review_summary_fields(db):
    tb = ToolBox(db, now_fn=at())
    tb.call("set_branch", {"branch": "PECHS"})
    tb.call("add_to_cart", {"menu_id": "MENU001"})
    r = tb.call("review_order", {"order_type": "pickup", "customer_name": "Ali", "phone": "03001234567",
                                 "pickup_time": "19:30", "payment": "card"})["review"]
    assert r["pickup_time"] == "19:30" and r["payment"] == "Pay by card at the counter"
    r = tb.call("review_order", {"order_type": "delivery", "customer_name": "Ali", "phone": "03001234567",
                                 "address": ADDRESS})["review"]
    assert r["landmark"] == "none" and r["rider_instructions"] == "none" and r["payment"] == "Cash on delivery"
    assert "pickup_time" not in r and "transfer" not in r


def test_api_transfer_received(client, db):
    make_user(db, "sana", "Sana Khan", "cashier", ["UTG-KHI-001"])
    h = {"Authorization": f"Bearer {client.post('/auth/login', json={'username': 'sana', 'pin': PIN}).json()['token']}"}
    no = order(db, payment="online")["order_no"]
    r = client.post(f"/orders/{no}/transfer-received", headers=h)
    assert r.status_code == 200 and r.json()["payment"]["transfer"]["received_by"] == "Sana Khan"
    make_user(db, "imran", "Imran Chef", "kitchen")
    k = {"Authorization": f"Bearer {client.post('/auth/login', json={'username': 'imran', 'pin': PIN}).json()['token']}"}
    assert client.post(f"/orders/{no}/transfer-received", headers=k).status_code == 403


def test_staff_card_shows_the_details(monkeypatch, db):
    no = order(db, landmark="near Agha's", delivery_instructions="Call at the gate", payment="online", minutes=-5)["order_no"]
    svc.change_status(db, no, svc.CONFIRMED, phone_confirmed=True)
    svc.change_status(db, no, svc.READY)
    staff = open_staff_app(monkeypatch, db, username="asif", name="Asif Ali", role="manager")
    go(staff, "Pickup & delivery")
    assert any("📍 Landmark: near Agha's" in c.value for c in staff.caption)
    assert any("For the rider: Call at the gate" in i.value for i in staff.info)
    assert any("**Online transfer**" in w.value for w in staff.warning)
    assert next(b for b in staff.button if b.key == f"{no}_{svc.OUT_FOR_DELIVERY}").disabled
    next(b for b in staff.button if b.key == f"{no}_transfer").click().run()
    assert svc.get_order(db, no)["payment"]["transfer"]["received_by"] == "Asif Ali"
    assert not next(b for b in staff.button if b.key == f"{no}_{svc.OUT_FOR_DELIVERY}").disabled
