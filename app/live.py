"""
LIVE ALERTS for the staff app: what is NEW since this screen last looked, and the sounds to play.

The staff app checks every few seconds (STAFF_REFRESH_SECONDS). Each open staff screen keeps a small memory (which orders
and bookings it has already announced). Anything not in that memory is new:

    order     a new order waiting for "Accept"                (people who can accept orders)
    kitchen   a new order in the kitchen (accepted, or ORDER_AUTO_ACCEPT is on)   (kitchen-only accounts, e.g. the tablet)
    cancelled an order in the kitchen was cancelled: stop cooking it      (kitchen-only accounts)
    waiting   an order STILL waiting for "Accept" after STAFF_ALERT_REPEAT_SECONDS: rings again until someone accepts
    booking   a new table booking made by a customer in the chat/app        (people who manage the floor or bookings)
    chat      a customer asked to talk to staff, or wrote again in a staff chat   (people who answer chats, app/livechat.py)
    complaint a customer reported a problem with an order        (people who handle complaints, app/complaints.py)

The first look after logging in only REMEMBERS what is already there: nobody wants ten rings for old orders. Nothing here
changes any data; it only reads.

The sounds are made right here as small WAV files (no sound files to download): a bright two-tone "ding-dong" for orders,
a softer single tone for bookings.
"""
import io
import math
import struct
import time
import wave
from functools import lru_cache

from chatbot.clock import now_pkt
from . import config
from . import orders as svc
from .common import iso

RATE = 22050


def _tone(freq: float, seconds: float, volume: float = 0.55) -> list:
    """One tone that fades out (sounds like a bell, not a beep)."""
    n = int(RATE * seconds)
    return [volume * math.exp(-4.0 * i / n) * (math.sin(2 * math.pi * freq * i / RATE)
                                               + 0.3 * math.sin(4 * math.pi * freq * i / RATE)) for i in range(n)]


def _wav(samples: list) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32000)) for s in samples))
    return buf.getvalue()


@lru_cache(maxsize=4)
def sound(kind: str = "order") -> bytes:
    """The WAV bytes for an alert: "order" (ding-dong, twice), "booking" (one soft tone) or "chat" (two quick notes)."""
    if kind == "booking":
        return _wav(_tone(660, 0.6, 0.45))
    if kind == "chat":                                                 # two quick rising notes, like a message
        return _wav(_tone(880, 0.18, 0.45) + [0.0] * int(RATE * 0.05) + _tone(1175, 0.3, 0.45))
    gap = [0.0] * int(RATE * 0.08)
    ding_dong = _tone(988, 0.32) + gap + _tone(784, 0.45)
    return _wav(ding_dong + [0.0] * int(RATE * 0.25) + ding_dong)


def fresh_sound(kind: str, n: int) -> bytes:
    """The same sound with `n` extra silent samples at the end: a different file each time, so the browser plays the
    second alert too instead of thinking it is the same one."""
    data = bytearray(sound(kind))
    extra = (n % 97) * 2
    data += b"\x00" * extra
    struct.pack_into("<I", data, 4, len(data) - 8)                  # RIFF size
    struct.pack_into("<I", data, 40, struct.unpack_from("<I", data, 40)[0] + extra)   # data chunk size
    return bytes(data)


def new_memory(branch_id: str, now=None) -> dict:
    return {"branch": branch_id, "orders": None, "bookings": None, "chats": None, "complaints": None,
            "tables": None, "since": iso(now or now_pkt()),
            "last_ring": 0.0, "rings": 0}


def check(db, memory: dict, *, watch: str, bookings: bool, chats: bool = False, complaints: bool = False, tables: bool = False, now_fn=now_pkt,
          clock=time.time) -> list:
    """What is new since the last check. `watch` = "accept" (new PENDING orders) or "kitchen" (new CONFIRMED orders)
    or "" (no order alerts). Returns events [{"kind", "text", "sound"}] and updates `memory` in place."""
    branch_id, now, events = memory["branch"], now_fn(), []
    status = {"accept": svc.PENDING, "kitchen": svc.CONFIRMED}.get(watch)
    if status:
        open_now = svc.list_orders(db, branch_id=branch_id, statuses=[status], oldest_first=True, limit=200)
        nos = {o["order_no"] for o in open_now}
        if watch == "kitchen" and memory["orders"]:            # left the kitchen's list because it was cancelled: stop cooking
            for o in svc.list_orders(db, branch_id=branch_id, statuses=[svc.CANCELLED], order_nos=memory["orders"] - nos):
                events.append({"kind": "cancelled", "sound": "order",
                               "text": f"🛑 Stop cooking {o['order_no']}: the order was cancelled"})
        if memory["orders"] is not None:
            for o in open_now:
                if o["order_no"] not in memory["orders"]:
                    icon = {"pickup": "🛍️", "dine_in": "🍽️", "delivery": "🛵"}.get(o["order_type"], "")
                    what = "New order" if watch == "accept" else "New in the kitchen"
                    events.append({"kind": "order" if watch == "accept" else "kitchen", "sound": "order",
                                   "text": f"🔔 {what}: {icon} {o['order_no']} · {len(o['lines'])} "
                                           f"{'dish' if len(o['lines']) == 1 else 'dishes'} · PKR {o['total_pkr']:,}"})
        memory["orders"] = nos
        repeat = config.STAFF_ALERT_REPEAT_SECONDS
        if watch == "accept" and repeat > 0 and not events and clock() - memory["last_ring"] >= repeat:
            waiting = [o for o in open_now if (svc.minutes_since(o.get("created_at"), now) or 0) * 60 >= repeat]
            if waiting:
                oldest = waiting[0]
                events.append({"kind": "waiting", "sound": "order",
                               "text": f"⏰ {oldest['order_no']} is still waiting for Accept "
                                       f"({svc.minutes_since(oldest.get('created_at'), now)} min)"
                                       + (f" · {len(waiting) - 1} more" if len(waiting) > 1 else "")})
    if bookings:
        made = list(db["reservations"].find({"branch_id": branch_id, "source": {"$in": ["chat", "app", "website"]}, "created_at": {"$gte": memory["since"]}},
                                            {"reservation_no": 1, "date": 1, "time": 1, "party_size": 1}))
        ids = {r["reservation_no"] for r in made}
        if memory["bookings"] is not None:
            for r in made:
                if r["reservation_no"] not in memory["bookings"]:
                    events.append({"kind": "booking", "sound": "booking",
                                   "text": f"📅 New booking: {r['reservation_no']} · {r['party_size']} guests · "
                                           f"{r['date']} {r['time']}"})
        memory["bookings"] = ids
    if chats:
        from . import livechat
        seen = memory.get("chats")
        now_open = {}
        for c in livechat.open_chats(db, branch_id, now_fn):
            asked = sum(1 for m in c.get("messages") or [] if m.get("from") == "customer")
            now_open[c["sid"]] = asked
            if seen is None:
                continue
            who = (c.get("customer") or {}).get("name") or "A customer"
            if c["sid"] not in seen:
                events.append({"kind": "chat", "sound": "chat",
                               "text": f"💬 {who} wants to talk to staff" + (f": {c['reason']}" if c.get("reason") else "")})
            elif asked > seen[c["sid"]]:
                events.append({"kind": "chat", "sound": "chat", "text": f"💬 New message from {who}"})
        memory["chats"] = now_open
    if complaints:
        made = list(db["complaints"].find({"branch_id": branch_id, "created_at": {"$gte": memory["since"]}},
                                          {"complaint_no": 1, "order_no": 1, "kind": 1}))
        ids = {c["complaint_no"] for c in made}
        if memory.get("complaints") is not None:
            from .complaints import KINDS
            for c in made:
                if c["complaint_no"] not in memory["complaints"]:
                    events.append({"kind": "complaint", "sound": "booking",
                                   "text": f"⚠️ Complaint {c['complaint_no']} about {c['order_no']}: "
                                           f"{KINDS.get(c['kind'], c['kind'])}"})
        memory["complaints"] = ids
    if tables:                                             # "call the waiter" / "bring the bill" (app/table_access.py)
        from . import table_access
        asked = {f"{r['_id']}@{r['at']}": r for r in table_access.open_requests(db, branch_id)}
        for key, r in asked.items():
            if memory.get("tables") is not None and key not in memory["tables"]:
                events.append({"kind": "table", "sound": "chat", "text": f"🙋 Table {r['table_no']} "
                               + ("wants the bill" if r["kind"] == "bill" else "calls the waiter")})
        memory["tables"] = set(asked)
    if events:
        memory["last_ring"] = clock()
        memory["rings"] += 1
    return events
