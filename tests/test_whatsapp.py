"""WhatsApp chatbot (app/whatsapp.py, chatbot/whatsapp_bot.py, app/routers/whatsapp.py, docs/WHATSAPP.md).
Meta is replaced by FakeClient: nothing leaves the computer; the tests read what WOULD have been sent."""
import hashlib
import hmac
import itertools
import json
from datetime import timedelta

import pytest

from app import config, livechat
from app import orders as svc
from app import whatsapp as wa
from chatbot.clock import now_pkt
from tests.test_chat_api import api, llm, register  # noqa: F401  (fixtures)
from tests.test_chatbot_agent import call, say

NUMBER, PHONE = "923001234567", "+923001234567"
PECHS = "UTG-KHI-001"
_ids = itertools.count(1)


@pytest.fixture()
def fake(monkeypatch):
    for key, value in {"WHATSAPP_ENABLED": True, "WHATSAPP_TOKEN": "test-token", "WHATSAPP_PHONE_NUMBER_ID": "PNID",
                       "WHATSAPP_APP_SECRET": "app-secret", "WHATSAPP_VERIFY_TOKEN": "my verify words"}.items():
        monkeypatch.setattr(config, key, value)
    client = wa.FakeClient()
    wa.set_client(client)
    yield client
    wa.set_client(None)


def payload(*messages, number=NUMBER, name="Ali Khan", pnid="PNID", statuses=None):
    value = {"messaging_product": "whatsapp", "metadata": {"display_phone_number": "15550001111", "phone_number_id": pnid},
             "contacts": [{"profile": {"name": name}, "wa_id": number}], "messages": list(messages)}
    if statuses:
        value["statuses"] = statuses
    return {"object": "whatsapp_business_account", "entry": [{"id": "WABA", "changes": [{"field": "messages",
                                                                                          "value": value}]}]}


def text(body, number=NUMBER, mid=None):
    return {"from": number, "id": mid or f"wamid.T{next(_ids)}", "timestamp": "1797456000", "type": "text",
            "text": {"body": body}}


def tap(choice_id, title="", number=NUMBER, kind="button_reply"):
    return {"from": number, "id": f"wamid.C{next(_ids)}", "type": "interactive",
            "interactive": {"type": kind, kind: {"id": choice_id, "title": title}}}


def audio(media_id="MEDIA1", number=NUMBER):
    return {"from": number, "id": f"wamid.A{next(_ids)}", "type": "audio",
            "audio": {"id": media_id, "mime_type": "audio/ogg; codecs=opus", "voice": True}}


def post(api, body: dict, secret="app-secret"):
    raw = json.dumps(body).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return api.post("/whatsapp/webhook", content=raw, headers={"Content-Type": "application/json",
                                                                "X-Hub-Signature-256": sig})


def sent(fake):
    """What went out, without the read receipts."""
    return [p for p in fake.sent if p.get("status") != "read"]


def body_of(p):
    return p["text"]["body"] if p["type"] == "text" else p["interactive"]["body"]["text"]


def ids_of(p):
    act = p["interactive"]["action"]
    if "buttons" in act:
        return [b["reply"]["id"] for b in act["buttons"]]
    return [r["id"] for s in act["sections"] for r in s["rows"]]


def tell(api, fake, *messages):
    fake.sent.clear()
    r = post(api, payload(*messages))
    assert r.status_code == 200, r.text
    return sent(fake)


# ------------------------------------------------------------------ the address Meta calls
def test_meta_checks_the_address(api, fake):
    q = {"hub.mode": "subscribe", "hub.verify_token": "my verify words", "hub.challenge": "1158201444"}
    r = api.get("/whatsapp/webhook", params=q)
    assert r.status_code == 200 and r.text == "1158201444"
    assert api.get("/whatsapp/webhook", params={**q, "hub.verify_token": "wrong"}).status_code == 403


def test_verify_needs_the_setting(api, monkeypatch):
    monkeypatch.setattr(config, "WHATSAPP_VERIFY_TOKEN", "")
    assert api.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "",
                                                "hub.challenge": "1"}).status_code == 503


def test_only_meta_can_send_messages(api, fake, llm):
    assert post(api, payload(text("hi")), secret="guessed").status_code == 401
    raw = json.dumps(payload(text("hi"))).encode()
    assert api.post("/whatsapp/webhook", content=raw, headers={"Content-Type": "application/json"}).status_code == 401
    assert fake.sent == [] and llm.seen == []


def test_switched_off_is_ignored_politely(api, monkeypatch):
    monkeypatch.setattr(config, "WHATSAPP_ENABLED", False)
    r = api.post("/whatsapp/webhook", json=payload(text("hi")))
    assert r.status_code == 200 and r.json()["ignored"]


def test_parse_keeps_only_customer_messages(monkeypatch):
    monkeypatch.setattr(config, "WHATSAPP_PHONE_NUMBER_ID", "PNID")
    body = payload(text("menu"), tap("menu|0", "Menu dikhao", kind="list_reply"), audio(),
                   {"from": NUMBER, "id": "wamid.IMG", "type": "image", "image": {"id": "x"}},
                   statuses=[{"status": "delivered", "id": "wamid.out1"}])
    msgs = wa.parse(body)
    assert [m["type"] for m in msgs] == ["text", "choice", "audio", "other"]
    assert msgs[0] == {"id": msgs[0]["id"], "from": NUMBER, "name": "Ali Khan", "type": "text", "text": "menu",
                       "choice": None, "media_id": None, "mime": None}
    assert msgs[1]["choice"] == "menu|0" and msgs[2]["media_id"] == "MEDIA1"
    assert wa.parse(payload(text("hi"), pnid="SOMEONE-ELSE")) == []


# ------------------------------------------------------------------ chatting
def test_first_message_gets_the_ai_answer_and_branch_buttons(api, fake, llm, db):
    llm.script.append(say("Assalam o Alaikum! **Urban Tandoor** mein khush aamdeed. Kaunsi branch?"))
    out = tell(api, fake, text("hi"))
    assert len(out) == 1 and out[0]["to"] == NUMBER and out[0]["type"] == "interactive"
    assert body_of(out[0]).startswith("Assalam o Alaikum! *Urban Tandoor*")              # WhatsApp bold
    assert ids_of(out[0]) == [f"branch|{PECHS}", "branch|UTG-KHI-002"]
    assert any(p.get("status") == "read" for p in fake.sent)                            # blue ticks
    doc = db.whatsapp_chats.find_one({"_id": NUMBER})
    assert doc["sid"] and doc["last_in"] and db.chat_sessions.find_one({"_id": doc["sid"]})
    assert "WHATSAPP CUSTOMER" in llm.seen[0]["system"] and "Ali Khan" in llm.seen[0]["system"]


def test_the_same_message_twice_is_answered_once(api, fake, llm):
    llm.script.append(say("Ji?"))
    msg = text("hi", mid="wamid.SAME")
    tell(api, fake, msg)
    assert tell(api, fake, msg) == [] and len(llm.seen) == 1


def test_an_app_account_with_the_same_number_is_used(api, fake, llm):
    register(api, phone="0300 1234567", name="Ali Raza")
    llm.script.append(say("Ji Ali sahab?"))
    tell(api, fake, text("salam"))
    assert "LOGGED-IN CUSTOMER" in llm.seen[0]["system"] and "Ali Raza" in llm.seen[0]["system"]


def test_a_strange_profile_name_is_not_used(api, fake, llm):
    llm.script.append(say("Ji?"))
    post(api, payload(text("hi"), name="😎😎 123"))
    assert "name not known yet" in llm.seen[0]["system"]


def branch_and_menu(api, fake):
    tell(api, fake, tap(f"branch|{PECHS}", "PECHS"))


def test_menu_lists_branch_and_adding_a_dish(api, fake, llm, db):
    llm.script.append(say("Ji?"))
    tell(api, fake, text("hi"))
    out = tell(api, fake, tap(f"branch|{PECHS}", "PECHS"))
    assert "Branch set to" in body_of(out[0]) and "menu|0" in ids_of(out[0])
    out = tell(api, fake, tap("menu|0", "Menu dikhao"))
    assert out[0]["interactive"]["type"] == "list"
    rows = out[0]["interactive"]["action"]["sections"][0]["rows"]
    assert 1 <= len(rows) <= 10 and all(len(r["title"]) <= 24 for r in rows)
    biryani_cat = next(r["id"] for r in rows if r["id"].startswith("cat|"))
    out = tell(api, fake, tap(biryani_cat, "x", kind="list_reply"))
    dishes = ids_of(out[0])
    assert dishes and all(d.startswith(("dish|", "cat|")) for d in dishes) and len(dishes) <= 10
    out = tell(api, fake, tap("dish|MENU001", "Chicken Biryani", kind="list_reply"))
    assert "Added 1 × Chicken Biryani" in body_of(out[0])
    assert any(i.startswith("add|") for i in ids_of(out[0])) and "checkout" in ids_of(out[0])   # the drink upsell
    upsell = next(i for i in ids_of(out[0]) if i.startswith("add|"))
    out = tell(api, fake, tap(upsell, "Haan, add karo"))
    assert "Added 1 ×" in body_of(out[0])
    sid = db.whatsapp_chats.find_one({"_id": NUMBER})["sid"]
    cart = db.chat_sessions.find_one({"_id": sid})["state"]["cart"]
    assert len(cart["lines"]) == 2 and llm.script == []                                   # buttons used no AI


def test_menu_before_a_branch_asks_for_the_branch(api, fake, llm):
    llm.script.append(say("Ji?"))
    tell(api, fake, text("hi"))
    out = tell(api, fake, tap("menu|0", "Menu"))
    assert "Pehle branch" in body_of(out[0]) and f"branch|{PECHS}" in ids_of(out[0])


def order_ready_for_review(api, fake, llm):
    llm.script.append(say("Ji?"))
    tell(api, fake, text("hi"))
    tell(api, fake, tap(f"branch|{PECHS}", "PECHS"))
    tell(api, fake, tap("dish|MENU001", "Chicken Biryani", kind="list_reply"))
    llm.script += [call(("review_order", {"order_type": "pickup"})), say("Apna order check kar lein.")]
    return tell(api, fake, tap("checkout", "Checkout"))


def test_checkout_inside_whatsapp(api, fake, llm, db):
    out = order_ready_for_review(api, fake, llm)
    body = body_of(out[0])
    assert "Order summary" in body and "1 × Chicken Biryani" in body and "*Total: Rs" in body
    assert ids_of(out[0]) == ["send|Haan, place karo", "send|Kuch change karna hai"]
    assert llm.seen[-2]["history"][-1]["text"] == "Checkout karna hai"
    llm.script += [call(("place_order", {})), say("Shukriya! Order place ho gaya.")]
    out = tell(api, fake, tap("send|Haan, place karo", "Haan, place karo"))
    order = db.orders.find_one()
    assert order["customer"]["phone"] == PHONE and order["customer"]["name"] == "Ali Khan"
    assert order["customer_account"] == PHONE and order["whatsapp_to"] == NUMBER
    assert f"*{order['_id']}*" in body_of(out[0]) and f"track|{order['_id']}" in ids_of(out[0])
    out = tell(api, fake, tap(f"track|{order['_id']}", "Track"))
    assert order["_id"] in body_of(out[0]) and "Order received" in body_of(out[0])


def place(api, fake, llm, db):
    order_ready_for_review(api, fake, llm)
    llm.script += [call(("place_order", {})), say("Order place ho gaya.")]
    tell(api, fake, tap("send|Haan, place karo", "Haan, place karo"))
    return db.orders.find_one()


# ------------------------------------------------------------------ order updates
def test_status_changes_reach_whatsapp(api, fake, llm, db):
    order = place(api, fake, llm, db)
    fake.sent.clear()
    if order["status"] == svc.PENDING:
        svc.change_status(db, order["_id"], svc.CONFIRMED, by="Asif", phone_confirmed=True)
        assert "accept ho gaya" in body_of(sent(fake)[-1])
    svc.change_status(db, order["_id"], svc.READY, by="Asif")
    assert "tayyar hai" in body_of(sent(fake)[-1]) and "PECHS" in body_of(sent(fake)[-1])
    n = len(sent(fake))
    svc.change_status(db, order["_id"], svc.COMPLETED, by="Asif")                   # not in WHATSAPP_ORDER_UPDATES
    assert len(sent(fake)) == n


def test_no_update_after_24_hours_or_when_the_customer_cancelled(api, fake, llm, db):
    order = place(api, fake, llm, db)
    if order["status"] != svc.PENDING:
        pytest.skip("this branch accepts orders by itself")
    fake.sent.clear()
    svc.cancel_by_customer(db, order["_id"], [order["_id"]])
    assert sent(fake) == []
    db.whatsapp_chats.update_one({"_id": NUMBER}, {"$set": {"last_in": (now_pkt() - timedelta(hours=25)).isoformat()}})
    assert wa.order_update(db, {**svc.get_order(db, order["_id"]), "status": "READY",
                                "status_history": [{"status": "READY", "by": "Asif"}]}) is False


def test_a_failed_send_never_blocks_the_kitchen(api, fake, llm, db):
    order = place(api, fake, llm, db)
    fake.fail = True
    nxt = svc.READY if order["status"] == svc.CONFIRMED else svc.CONFIRMED
    assert svc.change_status(db, order["_id"], nxt, by="Asif", phone_confirmed=True)["status"] == nxt


# ------------------------------------------------------------------ talk to staff
def test_staff_replies_go_to_whatsapp(api, fake, llm, db):
    llm.script.append(say("Ji?"))
    tell(api, fake, text("hi"))
    sid = db.whatsapp_chats.find_one({"_id": NUMBER})["sid"]
    llm.script += [call(("talk_to_staff", {"reason": "rider late"})), say("Staff ko bula diya hai.")]
    out = tell(api, fake, text("kisi insaan se baat karni hai"))
    assert body_of(out[0]) == "Staff ko bula diya hai." and len(out) == 1          # the "waiting" note is not repeated
    out = tell(api, fake, text("mera rider kahan hai?"))
    assert out == [] and len(llm.script) == 0                                       # the AI stays quiet
    livechat.staff_reply(db, sid, "Rider 5 minute mein pohanch jayega", staff_name="Asif Khan")
    assert body_of(sent(fake)[-1]) == "👤 *Asif* (Urban Tandoor): Rider 5 minute mein pohanch jayega"
    livechat.hand_back(db, sid, by="Asif Khan")
    assert "assistant" in body_of(sent(fake)[-1]).lower()


def test_nobody_answered_reaches_whatsapp_through_the_staff_page(api, fake, llm, db):
    llm.script += [say("Ji?"), call(("talk_to_staff", {})), say("Staff ko bula diya hai.")]
    tell(api, fake, text("hi"))
    tell(api, fake, text("staff se baat karni hai"))
    fake.sent.clear()
    later = now_pkt() + timedelta(minutes=config.LIVE_CHAT_WAIT_MINUTES + 1)
    assert wa.sweep(db, now_fn=lambda: later) == 1
    assert "koi staff member free nahi" in body_of(sent(fake)[0])
    assert wa.sweep(db, now_fn=lambda: later) == 0                                   # only once


# ------------------------------------------------------------------ voice notes: understand, then confirm
def test_voice_note_is_confirmed_before_it_is_used(api, fake, llm, db):
    fake.media_files["MEDIA1"] = (b"OggS" + b"\x00" * 3000, "audio/ogg; codecs=opus")
    llm.transcribe = lambda data, mime, instruction: "do chicken biryani chahiye"
    out = tell(api, fake, audio())
    assert '"do chicken biryani chahiye"' in body_of(out[0]) and ids_of(out[0]) == ["voice|yes", "voice|no"]
    assert llm.seen == []                                                            # nothing ordered yet
    llm.script.append(say("Kaunsi branch se?"))
    out = tell(api, fake, tap("voice|yes", "Haan"))
    assert body_of(out[0]).startswith("Kaunsi branch") and llm.seen[0]["history"][-1]["text"] == "do chicken biryani chahiye"
    assert "pending_voice" not in db.whatsapp_chats.find_one({"_id": NUMBER})


def test_voice_note_no_and_too_long(api, fake, llm):
    fake.media_files["MEDIA1"] = (b"OggS" + b"\x00" * 3000, "audio/ogg")
    llm.transcribe = lambda data, mime, instruction: "galat baat"
    tell(api, fake, audio())
    out = tell(api, fake, tap("voice|no", "Nahi"))
    assert "type kar dein" in body_of(out[0]) and llm.seen == []
    fake.media_files["BIG"] = (b"OggS" + b"\x00" * (config.VOICE_MAX_SECONDS * 5 * 1024), "audio/ogg")
    out = tell(api, fake, audio("BIG"))
    assert "second se chhota" in body_of(out[0])


def test_other_kinds_of_message_get_help(api, fake):
    out = tell(api, fake, {"from": NUMBER, "id": "wamid.IMG2", "type": "sticker", "sticker": {"id": "s"}})
    assert "text aur voice notes" in body_of(out[0])


# ------------------------------------------------------------------ limits and safety
def test_hourly_limit_is_told_once(api, fake, llm, monkeypatch):
    monkeypatch.setattr(config, "WHATSAPP_MAX_PER_HOUR", 2)
    llm.script += [say("1"), say("2")]
    tell(api, fake, text("a"))
    tell(api, fake, text("b"))
    assert "bohat messages" in body_of(tell(api, fake, text("c"))[0])
    assert tell(api, fake, text("d")) == []


def test_an_expired_chat_starts_again(api, fake, llm, db):
    llm.script += [say("1"), say("2")]
    tell(api, fake, text("a"))
    old = db.whatsapp_chats.find_one({"_id": NUMBER})["sid"]
    db.chat_sessions.delete_one({"_id": old})
    tell(api, fake, text("b"))
    assert db.whatsapp_chats.find_one({"_id": NUMBER})["sid"] != old


def test_ai_trouble_still_gets_an_answer(api, fake, llm):
    llm.script.append(RuntimeError("boom"))
    out = tell(api, fake, text("hi"))
    assert out and out[0]["type"] in ("text", "interactive")


def test_send_helpers_respect_whatsapp_limits():
    c = wa.FakeClient()
    wa.send_text(NUMBER, "x" * 5000, c)
    assert [len(p["text"]["body"]) for p in c.sent] == [4096, 904]
    c.sent.clear()
    wa.send_buttons(NUMBER, "y" * 1100, [{"id": str(i), "title": "A very long button title here"} for i in range(5)], c)
    assert c.sent[0]["type"] == "text" and len(c.sent[1]["interactive"]["action"]["buttons"]) == 3
    assert all(len(b["reply"]["title"]) <= 20 for b in c.sent[1]["interactive"]["action"]["buttons"])
    assert wa.wa_markdown("## Menu\n**Biryani** [link](https://x.y)") == "Menu\n*Biryani* link (https://x.y)"


def test_signature_check(monkeypatch):
    monkeypatch.setattr(config, "WHATSAPP_APP_SECRET", "s3")
    sig = "sha256=" + hmac.new(b"s3", b"{}", hashlib.sha256).hexdigest()
    assert wa.signature_ok(b"{}", sig) and not wa.signature_ok(b"{ }", sig) and not wa.signature_ok(b"{}", None)
    monkeypatch.setattr(config, "WHATSAPP_APP_SECRET", "")
    assert not wa.signature_ok(b"{}", sig)                                             # no secret: nothing is trusted


def test_the_real_client_calls_meta_correctly(monkeypatch):
    """Client builds the same requests Meta's docs show (no network: urlopen is replaced)."""
    import io
    seen = []

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=0):
        seen.append(req)
        if req.full_url.endswith("/MEDIA9"):
            return Resp(json.dumps({"url": "https://lookaside.fbsbx.com/x", "mime_type": "audio/ogg",
                                    "file_size": 10}).encode())
        if req.full_url.startswith("https://lookaside"):
            return Resp(b"OggS123456")
        return Resp(b'{"messages":[{"id":"wamid.X"}]}')
    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    c = wa.Client(token="TOKEN", phone_number_id="PNID", version="v23.0")
    assert c.post({"to": NUMBER, "type": "text", "text": {"body": "hi"}})["messages"][0]["id"] == "wamid.X"
    req = seen[0]
    assert req.full_url == "https://graph.facebook.com/v23.0/PNID/messages" and req.get_method() == "POST"
    assert req.headers["Authorization"] == "Bearer TOKEN"
    assert json.loads(req.data) == {"messaging_product": "whatsapp", "to": NUMBER, "type": "text", "text": {"body": "hi"}}
    assert c.media("MEDIA9", 1000) == (b"OggS123456", "audio/ogg")
    assert seen[-1].headers["Authorization"] == "Bearer TOKEN"
    with pytest.raises(wa.WhatsAppError):
        c.media("MEDIA9", 5)
