"""Abuse protection for the public chat (app/abuse.py): message limits, order and booking caps per phone and per chat,
and the 📞 'call to confirm' flag that staff must clear before accepting."""
from tests.staffkit import go, screens
from datetime import datetime, timedelta

import pytest

from app import abuse, activity, config
from app import orders as svc
from app import reservations as rsv
from chatbot.agent import ChatAgent
from chatbot.clock import PKT
from chatbot.tools import ToolBox
from tests.staffkit import open_staff_app
from tests.test_chatbot_agent import ScriptedLLM, call, say

T0 = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)
PHONE = "03001234567"


def at(minutes=0):
    return lambda: T0 + timedelta(minutes=minutes)


def chat_order(db, phone=PHONE, session="S1", items=None, minutes=0, **extra):
    return svc.create_order(db, source="chat", session_id=session, branch="PECHS", order_type="pickup",
                            customer_name="Ali Khan", phone=phone, items=items or [{"menu_id": "MENU001", "quantity": 1}],
                            now_fn=at(minutes), **extra)


def finish(db, order_no, minutes=1):
    svc.change_status(db, order_no, svc.CONFIRMED, phone_confirmed=True, now_fn=at(minutes))
    svc.change_status(db, order_no, svc.READY, now_fn=at(minutes + 10))
    svc.change_status(db, order_no, svc.COMPLETED, now_fn=at(minutes + 12))


# ------------------------------------------------------------------ 1. message limits
def test_message_limit_per_chat_per_hour_and_day(db, monkeypatch):
    monkeypatch.setattr(config, "CHAT_LIMIT_PER_HOUR", 3)
    monkeypatch.setattr(config, "CHAT_LIMIT_PER_DAY", 5)
    for _ in range(3):
        abuse.take_message(db, chat_id="S1", now_fn=at(0))
    with pytest.raises(abuse.LimitReached, match="in the last hour. Please try again in about 60 minutes"):
        abuse.take_message(db, chat_id="S1", now_fn=at(0))
    abuse.take_message(db, chat_id="S2", now_fn=at(0))                 # another chat is not affected
    for _ in range(2):
        abuse.take_message(db, chat_id="S1", now_fn=at(60))            # a new hour
    with pytest.raises(abuse.LimitReached, match="today. Please try again tomorrow"):
        abuse.take_message(db, chat_id="S1", now_fn=at(120))
    logged = activity.search(db, action="chat.limited")
    assert [e["detail"] for e in logged] == ["this chat reached 5 messages today", "this chat reached 3 messages this hour"]
    with pytest.raises(abuse.LimitReached):
        abuse.take_message(db, chat_id="S1", now_fn=at(121))
    assert len(activity.search(db, action="chat.limited")) == 2         # logged once per counter, not every refusal


def test_new_chats_from_one_internet_address_are_capped(db, monkeypatch):
    monkeypatch.setattr(config, "CHAT_IP_LIMIT_PER_HOUR", 2)
    abuse.take_message(db, chat_id="A", ip="39.32.10.5", now_fn=at())
    abuse.take_message(db, chat_id="B", ip="39.32.10.5", now_fn=at())
    with pytest.raises(abuse.LimitReached):
        abuse.take_message(db, chat_id="C", ip="39.32.10.5", now_fn=at())     # "New chat" does not reset it
    assert db.chat_limits.find_one({"_id": "chat:C|h|2026-11-17T15"})["count"] == 0   # all-or-nothing: given back
    abuse.take_message(db, chat_id="D", ip="8.8.4.4", now_fn=at())        # someone else is fine
    assert not any("39.32.10.5" in d["_id"] for d in db.chat_limits.find())  # addresses are stored only as a hash
    for private in ("10.0.0.5", "192.168.1.9", "127.0.0.1", "", None, "not-an-ip"):
        assert abuse.ip_key(private) is None                                   # a proxy's address is never limited


def test_whole_site_daily_ceiling(db, monkeypatch):
    monkeypatch.setattr(config, "CHAT_GLOBAL_LIMIT_PER_DAY", 2)
    abuse.take_message(db, chat_id="A", now_fn=at())
    abuse.take_message(db, chat_id="B", now_fn=at())
    with pytest.raises(abuse.LimitReached, match="very busy today"):
        abuse.take_message(db, chat_id="C", now_fn=at())


# ------------------------------------------------------------------ 2. order and booking caps
def test_open_orders_per_phone(db):
    a = chat_order(db, session="S1")
    chat_order(db, session="S2")
    with pytest.raises(svc.OrderError, match="already has 2 orders in progress") as exc:
        chat_order(db, session="S3")
    assert exc.value.status == 429 and a["order_no"] in str(exc.value)
    staff_made = svc.create_order(db, source="api", branch="PECHS", order_type="pickup", customer_name="Ali", phone=PHONE,
                                  items=[{"menu_id": "MENU001"}], now_fn=at())   # staff are never limited ...
    finish(db, a["order_no"])
    with pytest.raises(svc.OrderError):                                          # ... but their order is in progress too
        chat_order(db, session="S3", minutes=20)
    svc.change_status(db, staff_made["order_no"], svc.CANCELLED, reason="Duplicate", now_fn=at(15))
    chat_order(db, session="S3", minutes=20)                                   # one finished: room again
    assert activity.search(db, action="order.limited")[0]["detail"] == "2 orders already in progress for one phone number"


def test_orders_per_chat_per_day(db, monkeypatch):
    monkeypatch.setattr(config, "CHAT_MAX_ORDERS_PER_CHAT", 2)
    chat_order(db, phone="03001111111")
    chat_order(db, phone="03002222222")
    with pytest.raises(svc.OrderError, match="This chat has already placed 2 orders today"):
        chat_order(db, phone="03003333333")                                     # a new number does not help


def test_the_chat_hears_about_a_cap_at_the_review_step(db):
    chat_order(db, session="S1")
    chat_order(db, session="S2")
    tb = ToolBox(db, now_fn=at())
    tb.call("set_branch", {"branch": "PECHS"})
    tb.call("add_to_cart", {"menu_id": "MENU001"})
    r = tb.call("review_order", {"order_type": "pickup", "customer_name": "Ali", "phone": PHONE})
    assert "already has 2 orders in progress" in r["error"] and "do not try to place" in r["error"]
    assert tb.review is None


def test_upcoming_bookings_per_phone(db):
    def book(day):
        return rsv.create_reservation(db, source="chat", branch="PECHS", date=f"2026-11-{day}", time="20:00",
                                      party_size=2, guest_name="Sara", phone=PHONE, now_fn=at())
    book(18)
    book(19)
    with pytest.raises(rsv.ReservationError, match="already has 2 upcoming bookings") as exc:
        book(20)
    assert exc.value.status == 429
    rsv.create_reservation(db, source="staff", staff=True, branch="PECHS", date="2026-11-20", time="20:00",
                           party_size=2, guest_name="Sara", phone=PHONE, now_fn=at())   # staff can still book


# ------------------------------------------------------------------ 3. call to confirm
def test_why_an_order_gets_a_call(db, monkeypatch):
    first = chat_order(db)
    assert first["call_to_confirm"] == {"reasons": ["first order from this number"], "confirmed_by": None,
                                        "confirmed_at": None}
    finish(db, first["order_no"])
    regular = chat_order(db, minutes=30)
    assert "call_to_confirm" not in regular                                    # a known customer: no call needed
    big = chat_order(db, items=[{"menu_id": "MENU004", "quantity": 2}], minutes=31, session="S2")
    assert big["call_to_confirm"]["reasons"] == ["large order (PKR 5,900)", "this number already ordered twice today"]
    other = chat_order(db, phone="03009999999", session="S3")
    svc.change_status(db, other["order_no"], svc.REJECTED, reason="Kitchen too busy", now_fn=at(2))
    again = chat_order(db, phone="03009999999", session="S3", minutes=5)
    assert "rejected or cancelled in the last 30 days" in " ".join(again["call_to_confirm"]["reasons"])
    monkeypatch.setattr(config, "ORDER_CALL_TO_CONFIRM", False)
    assert "call_to_confirm" not in chat_order(db, phone="03008888888", session="S4")
    assert "call_to_confirm" not in svc.create_order(db, source="api", branch="PECHS", order_type="pickup",
                                                      customer_name="Ali", phone="03007777777",
                                                      items=[{"menu_id": "MENU001"}], now_fn=at())


def test_accepting_needs_the_call(db):
    no = chat_order(db)["order_no"]
    assert svc.customer_view(svc.get_order(db, no))["phone_check"].startswith("The restaurant will call")
    with pytest.raises(svc.OrderError, match="Call the customer first \\(first order from this number\\)") as exc:
        svc.change_status(db, no, svc.CONFIRMED, by="Ali Raza", now_fn=at(1))
    assert exc.value.status == 409
    order = svc.change_status(db, no, svc.CONFIRMED, by="Ali Raza", phone_confirmed=True, now_fn=at(2))
    assert order["call_to_confirm"]["confirmed_by"] == "Ali Raza" and not svc.needs_call(order)
    assert "phone_check" not in svc.customer_view(order)
    assert "(customer called to confirm)" in activity.search(db, action="order.status")[0]["detail"]
    other = chat_order(db, phone="03005555555", session="S2")["order_no"]
    svc.change_status(db, other, svc.REJECTED, reason="Fake order", now_fn=at(3))   # rejecting needs no call


def test_a_flagged_order_is_never_auto_accepted(db, monkeypatch):
    finish(db, chat_order(db, phone="03004444444", session="S0")["order_no"])     # a regular customer
    monkeypatch.setattr(config, "ORDER_AUTO_ACCEPT", True)
    assert chat_order(db, session="S1")["status"] == svc.PENDING                   # first-timer: waits for a call
    assert chat_order(db, phone="03004444444", session="S2", minutes=20)["status"] == svc.CONFIRMED   # regular: as before


def test_review_tells_the_customer_about_the_call(db):
    tb = ToolBox(db, now_fn=at())
    agent = ChatAgent(ScriptedLLM([call(("set_branch", {"branch": "PECHS"}), ("add_to_cart", {"menu_id": "MENU001"}),
                                        ("review_order", {"order_type": "pickup", "customer_name": "Ali", "phone": PHONE})),
                                   say("Please confirm.")]), tb, now_fn=at())
    reply = agent.chat("1 biryani pickup, Ali 03001234567")
    assert "will call this number" in reply.tool_log[-1]["result"]["review"]["phone_check"]


def test_api_accept_with_phone_confirmed(client, db):
    from tests.staffkit import make_user, PIN
    make_user(db, "boss", "Boss", "admin")
    h = {"Authorization": f"Bearer {client.post('/auth/login', json={'username': 'boss', 'pin': PIN}).json()['token']}"}
    no = chat_order(db)["order_no"]
    r = client.post(f"/orders/{no}/status", headers=h, json={"status": "CONFIRMED"})
    assert r.status_code == 409 and "Call the customer first" in r.json()["detail"]
    r = client.post(f"/orders/{no}/status", headers=h, json={"status": "CONFIRMED", "phone_confirmed": True})
    assert r.status_code == 200 and r.json()["call_to_confirm"]["confirmed_by"] == "Boss"


# ------------------------------------------------------------------ the two screens
def test_staff_screen_needs_the_tick(monkeypatch, db):
    no = chat_order(db, minutes=-5)["order_no"]
    staff = open_staff_app(monkeypatch, db, username="asif", name="Asif Ali", role="manager")
    go(staff, "New orders")
    assert any("**Call to confirm** before accepting: first order" in w.value for w in staff.warning)   # (📞 shows as the icon)
    accept = next(b for b in staff.button if b.key == f"{no}_CONFIRMED")
    assert accept.disabled
    staff.checkbox(key=f"{no}_called").check().run()
    next(b for b in staff.button if b.key == f"{no}_CONFIRMED").click().run()
    assert svc.get_order(db, no)["call_to_confirm"]["confirmed_by"] == "Asif Ali"


def test_customer_page_stops_at_the_limit(monkeypatch, db):
    from tests.test_chat_cards import page
    monkeypatch.setattr(config, "CHAT_LIMIT_PER_HOUR", 2)
    at_ = page(monkeypatch, db, [say("one"), say("two"), say("three")])
    for text in ("hi", "menu?", "and now?"):
        at_.chat_input[0].set_value(text).run()
    assert any("sent a lot of messages in the last hour" in w.value for w in at_.warning)
    assert [m.markdown[0].value for m in at_.chat_message if m.name == "assistant"][-1] == "two"   # the AI was not asked
