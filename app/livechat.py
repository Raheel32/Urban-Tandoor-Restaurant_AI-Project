"""
TALK TO STAFF - a customer asks for a real person; the bot goes quiet and a staff member answers from the staff page.

    bot answers ──(customer taps "Staff se baat karein", or asks the assistant)──► waiting for staff  (alert sound plays)
    waiting     ──(a staff member replies)──────────────────────────────────────► staff replies     (the AI is not called)
    waiting     ──(nobody within LIVE_CHAT_WAIT_MINUTES)────────────────────────► sorry + branch phone, back to the bot
    staff       ──("Hand back to bot", or LIVE_CHAT_IDLE_MINUTES with no message)► back to the bot

The live part of a chat lives next to the saved chat, in the same chat_sessions document, under `live`:
    live = {"state": "waiting" | "staff" | "ended", "asked_at", "reason", "branch_id", "branch_name", "customer",
            "picked_by", "picked_at", "last_at", "ended_at", "end_reason", "messages": [{"at", "from", "name", "text"}],
            "folded": False}
Staff replies are pushed straight into that list (one atomic update), so a staff reply and a customer message arriving at the
same moment can never overwrite each other. When the live part ends, the chat service folds it into the normal chat history
(chatbot/webchat.py), so the assistant knows what the staff said when it takes over again.

Nothing here calls the AI. Times are Karachi time.
"""
import logging
import re
from datetime import datetime, timedelta

from chatbot.clock import now_pkt
from . import activity
from . import config
from .common import clean, iso

log = logging.getLogger(__name__)

SESSIONS = "chat_sessions"
WAITING, STAFF, ENDED = "waiting", "staff", "ended"
ACTIVE = (WAITING, STAFF)
MAX_MESSAGES = 200
PHONE_RE = re.compile(r"(?<!\d)(?:\+?92|0)?[ -]?3\d{2}[ -]?\d{3}[ -]?\d{4}(?!\d)")


class LiveChatError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _when(text) -> datetime | None:
    try:
        return datetime.fromisoformat(text) if text else None
    except (TypeError, ValueError):
        return None


def mask_phones(text: str) -> str:
    """'call me on 0300 1234567' -> 'call me on 03** *** 4567' (staff lists and the chat history never show full numbers)."""
    def hide(m):
        digits = re.sub(r"\D", "", m.group(0))
        return f"03** *** {digits[-4:]}"
    return PHONE_RE.sub(hide, text or "")


def _doc(db, sid: str) -> dict | None:
    return db[SESSIONS].find_one({"_id": sid}, {"live": 1})


def phone_for(branch_name: str | None = None) -> str:
    return config.RESTAURANT_PHONE or "the restaurant"


# ------------------------------------------------------------------ the live part of one chat
def current(db, sid: str, now_fn=now_pkt) -> dict | None:
    """The live part of this chat, with the time limits applied (a waiting chat nobody picked up, a quiet staff chat).
    None = this chat never asked for staff."""
    doc = _doc(db, sid)
    live = (doc or {}).get("live")
    if not live:
        return None
    if live.get("state") in ACTIVE:
        now = now_fn()
        if live["state"] == WAITING and config.LIVE_CHAT_WAIT_MINUTES > 0 and \
                now - (_when(live.get("asked_at")) or now) >= timedelta(minutes=config.LIVE_CHAT_WAIT_MINUTES):
            note = (f"Maazrat, is waqt koi staff member free nahi hai. Aap {phone_for(live.get('branch_name'))} par call "
                    "kar sakte hain. Main (assistant) phir se aap ki madad ke liye haazir hoon.")
            live = _end(db, sid, now, "no_staff", "assistant", note) or live
        elif live["state"] == STAFF and config.LIVE_CHAT_IDLE_MINUTES > 0 and \
                now - (_when(live.get("last_at")) or now) >= timedelta(minutes=config.LIVE_CHAT_IDLE_MINUTES):
            note = "Staff ki baat-cheet khatam ho gayi. Ab main (assistant) phir se aap ki madad karunga."
            live = _end(db, sid, now, "quiet", "assistant", note) or live
    return live


def is_active(live: dict | None) -> bool:
    return bool(live) and live.get("state") in ACTIVE


def _end(db, sid: str, now: datetime, reason: str, by: str, note: str | None) -> dict | None:
    """End the live part ONCE (the filter on the state makes a double end impossible)."""
    msg = [{"at": iso(now), "from": "assistant", "name": "Assistant", "text": note}] if note else []
    db[SESSIONS].update_one({"_id": sid, "live.state": {"$in": list(ACTIVE)}},
                            {"$set": {"live.state": ENDED, "live.ended_at": iso(now), "live.end_reason": reason,
                                      "live.ended_by": by, "live.folded": False},
                             "$push": {"live.messages": {"$each": msg, "$slice": -MAX_MESSAGES}}})
    return (_doc(db, sid) or {}).get("live")


def request(db, sid: str, *, branch: dict | None, customer: dict | None, reason=None, now_fn=now_pkt) -> dict:
    """The customer asked for a person. Starts waiting (or keeps the chat that is already waiting / with staff)."""
    if not config.LIVE_CHAT_ENABLED:
        raise LiveChatError(f"Talking to staff in the chat is switched off. Please call {phone_for()}.", 403)
    live = current(db, sid, now_fn)
    if is_active(live):
        return live
    if _doc(db, sid) is None:
        raise LiveChatError("This chat was not found.", 404)
    now = now_fn()
    live = {"state": WAITING, "asked_at": iso(now), "last_at": iso(now), "reason": clean(reason, 200) or None,
            "branch_id": (branch or {}).get("_id"), "branch_name": (branch or {}).get("branch_name"),
            "customer": {k: (customer or {}).get(k) for k in ("name", "phone_masked")},
            "picked_by": None, "picked_at": None, "ended_at": None, "end_reason": None, "folded": False,
            "messages": [{"at": iso(now), "from": "assistant", "name": "Assistant",
                          "text": "Aap ki baat staff se karwa rahe hain. Thori der intezaar karein, koi staff member "
                                  "jald jawab dega."}]}
    db[SESSIONS].update_one({"_id": sid}, {"$set": {"live": live}})
    activity.log(db, "chat.staff_asked", by="customer", branch_id=live["branch_id"], ref=sid[:8], now=now,
                 detail=clean(reason, 120) or "Customer asked to talk to staff")
    return live


def customer_message(db, sid: str, text: str, now_fn=now_pkt) -> dict:
    live = current(db, sid, now_fn)
    if not is_active(live):
        raise LiveChatError("No staff chat is open.", 409)
    now = now_fn()
    db[SESSIONS].update_one({"_id": sid}, {"$set": {"live.last_at": iso(now), "live.unread": True},
                                           "$push": {"live.messages": {"$each": [{"at": iso(now), "from": "customer",
                                                                                  "name": "Customer",
                                                                                  "text": clean(text, 1000)}],
                                                                       "$slice": -MAX_MESSAGES}}})
    return current(db, sid, now_fn)


def staff_reply(db, sid: str, text: str, *, staff_name: str, now_fn=now_pkt) -> dict:
    """A staff member answers. The first answer picks the chat up (the customer then sees the staff member's first name)."""
    words = clean(text, 1000)
    if not words:
        raise LiveChatError("Type a reply first.")
    live = current(db, sid, now_fn)
    if not is_active(live):
        raise LiveChatError("This chat is no longer waiting for staff (it went back to the assistant).", 409)
    now = now_fn()
    first = (staff_name or "Staff").split()[0]
    changes = {"live.last_at": iso(now), "live.unread": False}
    if live["state"] == WAITING:
        changes.update({"live.state": STAFF, "live.picked_by": staff_name, "live.picked_at": iso(now)})
    db[SESSIONS].update_one({"_id": sid, "live.state": {"$in": list(ACTIVE)}},
                            {"$set": changes, "$push": {"live.messages": {"$each": [{"at": iso(now), "from": "staff",
                                                                                     "name": first, "text": words}],
                                                                          "$slice": -MAX_MESSAGES}}})
    if live["state"] == WAITING:
        activity.log(db, "chat.staff_picked", by=staff_name, branch_id=live.get("branch_id"), ref=sid[:8], now=now,
                     detail=f"Answered after {_minutes(live.get('asked_at'), now)} min")
    _to_whatsapp(db, sid, now_fn)
    return current(db, sid, now_fn)


def hand_back(db, sid: str, *, by: str, now_fn=now_pkt) -> dict | None:
    live = current(db, sid, now_fn)
    if not is_active(live):
        return live
    now = now_fn()
    note = "Shukriya! Ab main (assistant) phir se aap ki madad ke liye haazir hoon."
    done = _end(db, sid, now, "handed_back", by, note)
    activity.log(db, "chat.handed_back", by=by, branch_id=live.get("branch_id"), ref=sid[:8], now=now,
                 detail="Chat handed back to the assistant")
    _to_whatsapp(db, sid, now_fn)
    return done


def _to_whatsapp(db, sid: str, now_fn) -> None:
    """A chat that came from WhatsApp gets the staff's words there too (docs/WHATSAPP.md). Never fails the reply."""
    try:
        from . import whatsapp
        whatsapp.push_live(db, sid, now_fn)
    except Exception:
        logging.getLogger(__name__).exception("WhatsApp staff reply failed")


def mark_folded(db, sid: str) -> None:
    db[SESSIONS].update_one({"_id": sid, "live.state": ENDED}, {"$set": {"live.folded": True}})


def _minutes(start, now) -> int:
    t = _when(start)
    return max(0, int((now - t).total_seconds() // 60)) if t else 0


# ------------------------------------------------------------------ the staff page
def open_chats(db, branch_id: str | None = None, now_fn=now_pkt) -> list:
    """Chats waiting for staff or with staff now, waiting ones first (oldest first). Time limits are applied first."""
    query = {"live.state": {"$in": list(ACTIVE)}}
    out = []
    for doc in db[SESSIONS].find(query, {"live": 1}):
        live = current(db, doc["_id"], now_fn)                # may end it (nobody answered in time)
        if not is_active(live):
            continue
        if branch_id and live.get("branch_id") not in (None, branch_id):
            continue
        out.append({"sid": doc["_id"], **live})
    now = now_fn()
    for c in out:
        c["waiting_minutes"] = _minutes(c.get("asked_at"), now)
    out.sort(key=lambda c: (c["state"] != WAITING, c.get("asked_at") or ""))
    return out


def chat_for_staff(db, sid: str, full: bool = False) -> dict | None:
    """One chat as staff see it: the conversation before the handover (phones masked) and the live messages."""
    doc = db[SESSIONS].find_one({"_id": sid}, {"state": 1, "live": 1, "updated_at": 1, "message_count": 1})
    if doc is None:
        return None
    before = [{"from": "customer" if m.get("role") == "user" else "assistant", "text": mask_phones(m.get("content", ""))}
              for m in ((doc.get("state") or {}).get("transcript") or [])]
    live = doc.get("live") or {}
    return {"sid": sid, "before": before if full else before[-12:], "live": live,
            "messages": [{**m, "text": mask_phones(m["text"]) if m.get("from") == "customer" else m["text"]}
                         for m in live.get("messages") or []],
            "cart": ((doc.get("state") or {}).get("cart") or {}), "orders": (doc.get("state") or {}).get("orders") or []}


def history(db, *, limit: int = 40, search: str | None = None, staff_only: bool = False) -> list:
    """Recent customer chats for the Chat history screen (managers): newest first, phones masked."""
    query: dict = {"message_count": {"$gt": 0}}
    if staff_only:
        query["live"] = {"$exists": True}
    out = []
    for doc in db[SESSIONS].find(query, {"state": 1, "live": 1, "updated_at": 1, "message_count": 1}) \
            .sort("updated_at", -1).limit(400):
        transcript = (doc.get("state") or {}).get("transcript") or []
        live = doc.get("live") or {}
        words = " ".join(m.get("content", "") for m in transcript) + " " + \
            " ".join(m.get("text", "") for m in live.get("messages") or [])
        if search and search.lower() not in words.lower():
            continue
        first = next((m.get("content", "") for m in transcript if m.get("role") == "user"), "")
        out.append({"sid": doc["_id"], "updated_at": doc.get("updated_at"), "messages": doc.get("message_count", 0),
                    "first": mask_phones(first)[:80], "staff": bool(live), "orders": (doc.get("state") or {}).get("orders") or [],
                    "branch": ((doc.get("state") or {}).get("cart") or {}).get("branch_id")})
        if len(out) >= limit:
            break
    return out
