"""WhatsApp: talking to Meta's WhatsApp Cloud API (docs/WHATSAPP.md).

This file only knows WhatsApp: how to read what Meta sends us (the "webhook"), how to check that it really came from Meta,
and how to send text, buttons and lists back. What the bot SAYS is decided by chatbot/whatsapp_bot.py, which uses the
same ChatService as the customer app.

    customer's WhatsApp -> Meta -> POST /whatsapp/webhook (app/routers/whatsapp.py) -> chatbot/whatsapp_bot.py
    chatbot/whatsapp_bot.py -> send_*() here -> Meta (graph.facebook.com) -> customer's WhatsApp

Two things happen OUTSIDE a customer's message and are also sent from here:
    order_update()   an order placed on WhatsApp changes status (accepted, ready, on the way ...)  - app/orders.py
    push_live()      a staff member answers in "Live chats", or the staff chat ends                - app/livechat.py

WhatsApp's own limits that the code respects:
    a reply needs the customer to have written in the last 24 hours (the "customer service window")
    buttons: at most 3, titles at most 20 characters;  lists: at most 10 rows, titles at most 24 characters
    an interactive message's text: at most 1024 characters; a plain text message: at most 4096
"""
import hashlib
import hmac
import json
import logging
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from chatbot.clock import now_pkt
from . import config
from .common import iso

log = logging.getLogger(__name__)

CHATS = "whatsapp_chats"        # one per WhatsApp number: {_id: "923001234567", sid, last_in, live_key, live_sent, ...}
SEEN = "whatsapp_seen"          # message ids already handled (Meta sometimes sends the same message twice)
GRAPH = "https://graph.facebook.com"
BUTTONS_MAX, BUTTON_TITLE, ROW_TITLE, ROW_DESC, ROWS_MAX, BODY_MAX, TEXT_MAX = 3, 20, 24, 72, 10, 1024, 4096


class WhatsAppError(Exception):
    pass


def enabled() -> bool:
    return config.WHATSAPP_ENABLED and bool(config.WHATSAPP_TOKEN and config.WHATSAPP_PHONE_NUMBER_ID)


# ---------------------------------------------------------------- 1. is it really Meta?
def signature_ok(body: bytes, header: str | None) -> bool:
    """Meta signs every webhook with the App Secret: header 'X-Hub-Signature-256: sha256=<hex>'. Without a match the
    request is NOT from Meta (anyone on the internet can call our address) and must be ignored."""
    secret = config.WHATSAPP_APP_SECRET
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[7:].strip())


# ---------------------------------------------------------------- 2. what did the customer send?
def parse(payload: dict) -> list:
    """Meta's webhook JSON -> a simple list of incoming messages:
        {"id", "from" (digits, e.g. "923001234567"), "name" (WhatsApp profile name), "type": text|choice|audio|other,
         "text", "choice" (the id of the button / list row they tapped), "media_id", "mime"}
    Delivery receipts ("delivered", "read") and messages to other numbers are left out."""
    out = []
    for entry in (payload or {}).get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            if config.WHATSAPP_PHONE_NUMBER_ID and \
                    str((value.get("metadata") or {}).get("phone_number_id") or "") != config.WHATSAPP_PHONE_NUMBER_ID:
                continue                                  # meant for another number of the same Meta app
            names = {c.get("wa_id"): ((c.get("profile") or {}).get("name") or "") for c in value.get("contacts") or []}
            for s in value.get("statuses") or []:
                if s.get("status") == "failed":
                    log.warning("WhatsApp could not deliver a message: %s", (s.get("errors") or [{}])[0].get("title"))
            for m in value.get("messages") or []:
                kind, sender = m.get("type"), re.sub(r"\D", "", str(m.get("from") or ""))
                if not sender or not m.get("id"):
                    continue
                msg = {"id": str(m["id"])[:200], "from": sender, "name": names.get(m.get("from"), ""), "type": "other",
                       "text": "", "choice": None, "media_id": None, "mime": None}
                if kind == "text":
                    msg.update(type="text", text=((m.get("text") or {}).get("body") or ""))
                elif kind == "interactive":
                    it = m.get("interactive") or {}
                    reply = it.get("button_reply") or it.get("list_reply") or {}
                    msg.update(type="choice", choice=str(reply.get("id") or "")[:200], text=reply.get("title") or "")
                elif kind == "button":                    # a tap on a template's quick-reply button
                    b = m.get("button") or {}
                    msg.update(type="text", text=b.get("text") or b.get("payload") or "")
                elif kind == "audio":
                    a = m.get("audio") or {}
                    msg.update(type="audio", media_id=a.get("id"), mime=a.get("mime_type"))
                out.append(msg)
    return out


def first_time(db, message_id: str) -> bool:
    """True the first time a message id is seen. Meta re-sends a message when our answer was slow or lost."""
    from pymongo.errors import DuplicateKeyError
    try:
        db[SEEN].insert_one({"_id": message_id, "expires_at": datetime.now(timezone.utc) + timedelta(days=3)})
        return True
    except DuplicateKeyError:
        return False


# ---------------------------------------------------------------- 3. sending (Meta's Graph API)
class Client:
    """Sends messages through Meta. Tests use FakeClient (below), which only records what would be sent."""

    def __init__(self, token: str | None = None, phone_number_id: str | None = None, version: str | None = None,
                 timeout: float = 15):
        self.token = token or config.WHATSAPP_TOKEN
        self.phone_number_id = phone_number_id or config.WHATSAPP_PHONE_NUMBER_ID
        self.version = version or config.WHATSAPP_API_VERSION
        self.timeout = timeout

    def _request(self, url: str, data: dict | None = None) -> bytes:
        req = urllib.request.Request(url, method="POST" if data is not None else "GET",
                                     data=json.dumps(data).encode() if data is not None else None,
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:400].decode("utf-8", "replace")
            raise WhatsAppError(f"Meta answered {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise WhatsAppError(f"Could not reach Meta: {exc}") from exc

    def post(self, payload: dict) -> dict:
        url = f"{GRAPH}/{self.version}/{self.phone_number_id}/messages"
        return json.loads(self._request(url, {"messaging_product": "whatsapp", **payload}) or b"{}")

    def media(self, media_id: str, max_bytes: int) -> tuple:
        """A voice note's bytes: Meta first gives a short-lived link, then the file (both need the token)."""
        info = json.loads(self._request(f"{GRAPH}/{self.version}/{media_id}") or b"{}")
        if int(info.get("file_size") or 0) > max_bytes:
            raise WhatsAppError("too big")
        data = self._request(info["url"])
        if len(data) > max_bytes:
            raise WhatsAppError("too big")
        return data, info.get("mime_type")


class FakeClient:
    """For tests and for trying the bot without Meta: keeps what would have been sent in .sent."""

    def __init__(self):
        self.sent, self.media_files, self.fail = [], {}, False

    def post(self, payload: dict) -> dict:
        if self.fail:
            raise WhatsAppError("Meta answered 400: test failure")
        self.sent.append(payload)
        return {"messages": [{"id": f"wamid.fake{len(self.sent)}"}]}

    def media(self, media_id: str, max_bytes: int) -> tuple:
        data, mime = self.media_files[media_id]
        if len(data) > max_bytes:
            raise WhatsAppError("too big")
        return data, mime


_client = None


def client():
    global _client
    if _client is None:
        _client = Client()
    return _client


def set_client(c) -> None:
    """Tests (and the demo) swap in FakeClient."""
    global _client
    _client = c


def wa_markdown(text: str) -> str:
    """The bot writes **bold** (Markdown); WhatsApp writes *bold*. Headings and links are made plain."""
    text = re.sub(r"\*\*(.+?)\*\*", r"*\1*", text or "")
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.M)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 (\2)", text)
    return text.strip()


def _cut(text: str, n: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def send_text(to: str, text: str, c=None) -> None:
    text = wa_markdown(text)
    while text:                                          # longer than WhatsApp allows: send it in parts
        part, text = text[:TEXT_MAX], text[TEXT_MAX:]
        (c or client()).post({"to": to, "type": "text", "text": {"body": part, "preview_url": False}})


def send_buttons(to: str, body: str, buttons: list, c=None) -> None:
    """buttons: [{"id", "title"}], at most 3 (WhatsApp's limit)."""
    body = wa_markdown(body) or "👇"
    if len(body) > BODY_MAX:                             # too long for a button message: the text goes first
        send_text(to, body, c)
        body = "👇"
    (c or client()).post({"to": to, "type": "interactive", "interactive": {
        "type": "button", "body": {"text": body},
        "action": {"buttons": [{"type": "reply", "reply": {"id": b["id"][:256], "title": _cut(b["title"], BUTTON_TITLE)}}
                               for b in buttons[:BUTTONS_MAX]]}}})


def send_list(to: str, body: str, button: str, rows: list, title: str = "Menu", c=None) -> None:
    """A list the customer opens with `button`: rows [{"id", "title", "description"?}], at most 10 (WhatsApp's limit)."""
    body = wa_markdown(body) or "👇"
    if len(body) > BODY_MAX:
        send_text(to, body, c)
        body = "👇"
    section = {"title": _cut(title, ROW_TITLE), "rows": [
        {"id": r["id"][:200], "title": _cut(r["title"], ROW_TITLE),
         **({"description": _cut(r["description"], ROW_DESC)} if r.get("description") else {})} for r in rows[:ROWS_MAX]]}
    (c or client()).post({"to": to, "type": "interactive", "interactive": {
        "type": "list", "body": {"text": body}, "action": {"button": _cut(button, BUTTON_TITLE), "sections": [section]}}})


def mark_read(message_id: str, c=None) -> None:
    """The two blue ticks: the customer sees the message arrived. Never fails the conversation."""
    try:
        (c or client()).post({"status": "read", "message_id": message_id})
    except WhatsAppError:
        pass


# ---------------------------------------------------------------- 4. the chat for each number
def chat_doc(db, number: str) -> dict | None:
    return db[CHATS].find_one({"_id": number})


def window_open(doc: dict | None, now: datetime) -> bool:
    """WhatsApp lets a business send normal messages only within 24 hours of the customer's last message."""
    last = (doc or {}).get("last_in")
    try:
        return bool(last) and now - datetime.fromisoformat(last) < timedelta(hours=23, minutes=55)
    except ValueError:
        return False


def _safe_send(db, number: str, text: str, now_fn=now_pkt) -> bool:
    """A message we start ourselves (order update, staff reply). Only inside the 24-hour window; never raises."""
    if not enabled() and _client is None:
        return False
    if not window_open(chat_doc(db, number), now_fn()):
        log.info("WhatsApp: the 24-hour window for %s is closed; message not sent", number[-4:])
        return False
    try:
        send_text(number, text)
        db[CHATS].update_one({"_id": number}, {"$set": {"last_out": iso(now_fn())}, "$inc": {"sent": 1}})
        return True
    except WhatsAppError as exc:
        log.warning("WhatsApp send to %s failed: %s", number[-4:], exc)
        return False


# ---------------------------------------------------------------- 5. order updates (called by app/orders.py)
UPDATE_TEXT = {
    "CONFIRMED": "✅ *{no}* accept ho gaya! Khana ban raha hai{eta}.",
    "READY": {"pickup": "🛍️ *{no}* tayyar hai. Aap {branch} se pick kar sakte hain.",
              "dine_in": "🍽️ *{no}* tayyar hai, abhi serve ho raha hai.",
              "delivery": "📦 *{no}* tayyar hai, rider jald nikalega."},
    "OUT_FOR_DELIVERY": "🛵 *{no}* rider ke saath raste mein hai.{rider}",
    "COMPLETED": "🙏 *{no}* mukammal. Urban Tandoor ka shukriya! Koi masla ho toh yahin likh dein.",
    "REJECTED": "❌ Maazrat, *{no}* restaurant accept nahi kar saka{why}. Aap dobara order kar sakte hain ya call karein.",
    "CANCELLED": "❌ *{no}* cancel ho gaya{why}.",
}


def order_update(db, order: dict, now_fn=now_pkt) -> bool:
    """An order placed on WhatsApp changed status: tell the customer there (only the statuses in
    WHATSAPP_ORDER_UPDATES). Called after the status is saved; a failure here never undoes anything."""
    number, status = order.get("whatsapp_to"), order.get("status")
    if not number or status not in config.WHATSAPP_ORDER_UPDATES:
        return False
    last = (order.get("status_history") or [{}])[-1]
    if str(last.get("by") or "").startswith("customer"):
        return False                                     # the customer did it themselves: the bot already answered
    template = UPDATE_TEXT.get(status)
    if isinstance(template, dict):
        template = template.get(order.get("order_type"), template["delivery"])
    note = next((h.get("note") for h in reversed(order.get("status_history") or []) if h.get("status") == status), None)
    eta = order.get("estimated_minutes")
    rider = ""
    if order.get("rider"):
        from .riders import local_phone
        rider = f"\nRider: {order['rider']['name']}, {local_phone(order['rider']['phone'])}"
    text = template.format(no=order["order_no"], branch=order.get("branch_name") or "branch",
                           eta=f" (andaazan {eta} min)" if eta and status == "CONFIRMED" else "",
                           why=f": {note}" if note else "", rider=rider)
    if status == "COMPLETED" and order.get("points_earned"):
        text += f"\n🎁 Aap ko {order['points_earned']:,} points mile."
    elif status in ("REJECTED", "CANCELLED") and order.get("points"):
        text += f"\n🎁 Aap ke {order['points']['used']:,} points wapas aa gaye."
    return _safe_send(db, number, text, now_fn)


# ---------------------------------------------------------------- 5b. "how was your food?" (docs/RATINGS.md)
STAR_WORDS = {5: "Zabardast", 4: "Achha", 3: "Theek", 2: "Kharab", 1: "Bohat kharab"}
RATING_QUIET_MINUTES = 5          # a customer who is writing right now is not interrupted


def star_rows(order_no: str, what: str) -> list:
    """The five rows of a stars list. what: "food", "service" or a dish's menu_id."""
    return [{"id": f"rate|{order_no}|{what}|{n}", "title": f"{'⭐' * n} {STAR_WORDS[n]}"} for n in range(5, 0, -1)]


def ask_ratings(db, now_fn=now_pkt, c=None) -> int:
    """Ask about WhatsApp orders completed RATING_ASK_MINUTES ago. Run every minute by the API (app/main.py) and by the
    staff page. Each order is claimed first, so it is asked about once even when both run. A closed 24-hour window or a
    failed send means: not asked (the app still offers it)."""
    from . import ratings
    if not config.RATINGS_ENABLED or (not enabled() and _client is None):
        return 0
    now, count = now_fn(), 0
    due = {"status": "COMPLETED", "whatsapp_to": {"$exists": True}, "rating_asked_at": {"$exists": False},
           "completed_at": {"$gte": iso(now - timedelta(hours=config.RATING_ASK_HOURS)),
                            "$lte": iso(now - timedelta(minutes=config.RATING_ASK_MINUTES))}}
    for order in list(db["orders"].find(due).limit(50)):
        number = order["whatsapp_to"]
        doc = chat_doc(db, number)
        last = (doc or {}).get("last_in")
        if last and now - datetime.fromisoformat(last) < timedelta(minutes=RATING_QUIET_MINUTES):
            continue                                     # they are writing: try again in a minute
        claimed = db["orders"].update_one({"_id": order["_id"], "rating_asked_at": {"$exists": False}},
                                          {"$set": {"rating_asked_at": iso(now)}})
        if claimed.modified_count != 1 or ratings.get(db, order["_id"]) or not window_open(doc, now):
            continue
        try:
            send_list(number, f"🙏 *{order['_id']}* ka shukriya! Khana kaisa laga?", "⭐ Rate karein",
                      star_rows(order["_id"], "food"), "Khana", c)
        except WhatsAppError as exc:
            log.warning("WhatsApp rating question to %s failed: %s", number[-4:], exc)
            continue
        db[CHATS].update_one({"_id": number}, {"$set": {"last_out": iso(now), "rating_wait": {
            "order_no": order["_id"], "step": "food", "at": iso(now)}}, "$inc": {"sent": 1}})
        count += 1
    return count


# ---------------------------------------------------------------- 6. staff replies (called by app/livechat.py)
def push_live(db, sid: str, now_fn=now_pkt) -> int:
    """Send the staff (and assistant) messages of a Live chat that the WhatsApp customer has not had yet."""
    doc = db[CHATS].find_one({"sid": sid})
    if not doc:
        return 0
    live = (db["chat_sessions"].find_one({"_id": sid}, {"live": 1}) or {}).get("live") or {}
    messages, key = live.get("messages") or [], live.get("asked_at")
    sent = int(doc.get("live_sent") or 0) if doc.get("live_key") == key else 0
    count = 0
    for m in messages[sent:]:
        if m.get("from") == "staff":
            count += _safe_send(db, doc["_id"], f"👤 *{m.get('name') or 'Staff'}* (Urban Tandoor): {m.get('text', '')}", now_fn)
        elif m.get("from") == "assistant":
            count += _safe_send(db, doc["_id"], m.get("text", ""), now_fn)
    db[CHATS].update_one({"_id": doc["_id"]}, {"$set": {"live_key": key, "live_sent": len(messages)}})
    return count


def mark_live_seen(db, number: str, sid: str) -> None:
    """After the bot answered a message itself, everything in the Live chat so far counts as delivered."""
    live = (db["chat_sessions"].find_one({"_id": sid}, {"live": 1}) or {}).get("live") or {}
    db[CHATS].update_one({"_id": number}, {"$set": {"live_key": live.get("asked_at"),
                                                    "live_sent": len(live.get("messages") or [])}})


def sweep(db, now_fn=now_pkt) -> int:
    """Run by the staff page every few seconds: applies the Live chat time limits (nobody answered within 5 minutes,
    a quiet staff chat) to WhatsApp chats and sends what came out of it."""
    from . import livechat
    sent = 0
    for doc in db[CHATS].find({"sid": {"$ne": None}}, {"sid": 1}).limit(200):
        live = (db["chat_sessions"].find_one({"_id": doc["sid"], "live.state": {"$in": list(livechat.ACTIVE)}},
                                             {"_id": 1}))
        if live:
            livechat.current(db, doc["sid"], now_fn)        # ends it if a time limit passed (adds the assistant's note)
            sent += push_live(db, doc["sid"], now_fn)
    return sent
