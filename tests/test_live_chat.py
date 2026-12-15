"""Talk to staff (app/livechat.py): the customer asks for a person, the AI goes quiet, a staff member answers, the chat goes
back to the assistant (button, quiet time, or nobody answering), the history keeps what was said, alerts, and the screens."""
from datetime import datetime, timedelta

import pytest

from app import live
from app import livechat as lch
from chatbot.clock import PKT
from chatbot.tools import ToolBox
from tests.test_chat_api import api, chat_with_biryani, llm, new_chat  # noqa: F401  (fixtures)
from tests.test_chatbot_agent import say

PECHS = "UTG-KHI-001"


class Clock:
    def __init__(self):
        self.t = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)

    def __call__(self):
        return self.t

    def wait(self, minutes):
        self.t += timedelta(minutes=minutes)


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    import app.livechat
    monkeypatch.setattr(app.livechat, "now_pkt", c)
    return c


def session(db, sid="S" * 22):
    db["chat_sessions"].insert_one({"_id": sid, "state": {"transcript": [{"role": "user", "content": "my number 0300 1234567"},
                                                                        {"role": "assistant", "content": "Thanks"}]},
                                    "message_count": 1})
    return sid


# ------------------------------------------------------------------ the rules
def test_ask_answer_and_hand_back(db, clock):
    sid = session(db)
    live_ = lch.request(db, sid, branch={"_id": PECHS, "branch_name": "PECHS"}, customer={"name": "Ali"},
                        reason="wrong address", now_fn=clock)
    assert live_["state"] == "waiting" and "staff se karwa rahe" in live_["messages"][0]["text"]
    lch.customer_message(db, sid, "jaldi please", now_fn=clock)
    clock.wait(2)
    answered = lch.staff_reply(db, sid, "Ji, address bata dein", staff_name="Sana Malik", now_fn=clock)
    assert answered["state"] == "staff" and answered["picked_by"] == "Sana Malik"
    assert answered["messages"][-1] == {"at": answered["messages"][-1]["at"], "from": "staff", "name": "Sana",
                                        "text": "Ji, address bata dein"}
    done = lch.hand_back(db, sid, by="Sana", now_fn=clock)
    assert done["state"] == "ended" and done["end_reason"] == "handed_back" and done["folded"] is False
    with pytest.raises(lch.LiveChatError, match="no longer waiting"):
        lch.staff_reply(db, sid, "hello?", staff_name="Sana", now_fn=clock)
    assert db["activity_log"].count_documents({"action": {"$regex": "^chat."}}) == 3


def test_nobody_answers_or_the_chat_goes_quiet(db, clock, monkeypatch):
    monkeypatch.setattr("app.config.RESTAURANT_PHONE", "021-111-222-333")
    sid = session(db)
    lch.request(db, sid, branch=None, customer=None, now_fn=clock)
    clock.wait(5)
    ended = lch.current(db, sid, clock)
    assert ended["end_reason"] == "no_staff" and "021-111-222-333" in ended["messages"][-1]["text"]
    lch.request(db, sid, branch=None, customer=None, now_fn=clock)               # asks again later: a new wait
    lch.staff_reply(db, sid, "Ji?", staff_name="Asif", now_fn=clock)
    clock.wait(9)
    assert lch.current(db, sid, clock)["state"] == "staff"
    clock.wait(1)
    assert lch.current(db, sid, clock)["end_reason"] == "quiet"


def test_staff_lists_mask_phone_numbers(db, clock):
    sid = session(db)
    lch.request(db, sid, branch={"_id": PECHS, "branch_name": "PECHS"}, customer={"name": "Ali"}, now_fn=clock)
    lch.customer_message(db, sid, "call me 0321-7654321", now_fn=clock)
    chats = lch.open_chats(db, PECHS, clock)
    assert [c["sid"] for c in chats] == [sid] and chats[0]["waiting_minutes"] == 0
    seen = lch.chat_for_staff(db, sid)
    assert seen["before"][0]["text"] == "my number 03** *** 4567"
    assert seen["messages"][-1]["text"] == "call me 03** *** 4321"
    assert lch.history(db, search="number")[0]["first"] == "my number 03** *** 4567"
    assert lch.open_chats(db, "UTG-KHI-002", clock) == []


def test_alerts_ring_for_a_new_chat_and_a_new_message(db, clock):
    sid = session(db)
    memory = live.new_memory(PECHS)
    assert live.check(db, memory, watch="", bookings=False, chats=True, now_fn=clock) == []
    lch.request(db, sid, branch={"_id": PECHS, "branch_name": "PECHS"}, customer={"name": "Ali"}, reason="refund",
                now_fn=clock)
    events = live.check(db, memory, watch="", bookings=False, chats=True, now_fn=clock)
    assert events[0]["sound"] == "chat" and "Ali wants to talk to staff: refund" in events[0]["text"]
    assert live.check(db, memory, watch="", bookings=False, chats=True, now_fn=clock) == []
    lch.customer_message(db, sid, "hello?", now_fn=clock)
    assert "New message from Ali" in live.check(db, memory, watch="", bookings=False, chats=True, now_fn=clock)[0]["text"]
    assert live.sound("chat")[:4] == b"RIFF"


# ------------------------------------------------------------------ the app
def test_the_app_chat_goes_quiet_while_staff_answer(api, db, llm):
    sid, _ = chat_with_biryani(api)
    calls = len(llm.seen)
    asked = api.post(f"/chat/{sid}/staff", json={"reason": "change my order"}).json()
    assert asked["live"]["state"] == "waiting" and asked["messages"][-1]["role"] == "assistant"
    sent = api.post(f"/chat/{sid}/message", json={"text": "kya koi hai?"}).json()
    assert sent["reply"]["to_staff"] and sent["messages"][-1] == {"role": "user", "text": "kya koi hai?"}
    assert len(llm.seen) == calls                                                 # the AI was not asked
    lch.staff_reply(db, sid, "Ji, Sana here. Kya change karna hai?", staff_name="Sana Malik")
    polled = api.get(f"/chat/{sid}/live").json()
    assert polled["live"] == {"state": "staff", "staff_name": "Sana", "asked_at": polled["live"]["asked_at"],
                              "end_reason": None, "phone": None}
    assert polled["messages"][-1] == {"role": "staff", "text": "Ji, Sana here. Kya change karna hai?", "name": "Sana"}
    lch.hand_back(db, sid, by="Sana")
    after = api.get(f"/chat/{sid}/live").json()
    assert after["live"]["state"] == "ended"
    texts = [m["text"] for m in after["messages"]]
    assert texts.count("kya koi hai?") == 1 and "[Staff Sana] Ji, Sana here. Kya change karna hai?" in "\n".join(texts)
    llm.script.append(say("Ji, bataiye."))
    reply = api.post(f"/chat/{sid}/message", json={"text": "theek hai"}).json()     # the AI is back
    assert reply["reply"]["text"] == "Ji, bataiye." and len(llm.seen) == calls + 1
    history = str(llm.seen[-1]["history"])
    assert "[Staff Sana]" in history                                              # it knows what the staff said


def test_the_assistant_can_call_staff(db):
    sid = session(db)
    tb = ToolBox(db, session_id=sid)
    r = tb.call("talk_to_staff", {"reason": "wants a refund"})
    assert r["asked"] and r["state"] == "waiting" and lch.current(db, sid)["reason"] == "wants a refund"
    assert "not available" in ToolBox(db).call("talk_to_staff", {})["error"]


# ------------------------------------------------------------------ the staff screens
def test_the_live_chats_and_history_screens(monkeypatch, db):
    from tests.staffkit import open_staff_app
    sid = session(db)
    lch.request(db, sid, branch={"_id": PECHS, "branch_name": "PECHS"}, customer={"name": "Ali"}, reason="refund")
    at = open_staff_app(monkeypatch, db, username="sana", name="Sana Malik", role="cashier")
    assert "Live chats" in at.sidebar.radio(key="view").options and "Chat history" not in at.sidebar.radio(key="view").options
    assert any("1 customer(s) waiting" in c.value for c in at.sidebar.caption)
    at.sidebar.radio(key="view").set_value("Live chats").run()
    assert not at.exception and "Reason: refund" in "".join(c.value for c in at.caption)
    at.text_area(key=f"chat_reply_{sid}").set_value("Ji, main Sana. Bataiye?")
    at.button(key=f"chat_send_{sid}").click().run()
    assert not at.exception and lch.current(db, sid)["picked_by"] == "Sana Malik"
    at.button(key=f"chat_back_{sid}").click().run()
    assert lch.current(db, sid)["state"] == "ended"
    boss = open_staff_app(monkeypatch, db, username="asif", name="Asif", role="manager")
    boss.sidebar.radio(key="view").set_value("Chat history").run()
    assert not boss.exception and any("03** *** 4567" in m.value for m in boss.markdown)
