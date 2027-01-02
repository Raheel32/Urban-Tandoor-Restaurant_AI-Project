"""
ABUSE PROTECTION for the public customer chat (see docs/PROTECTION.md).

The customer chat is open to anyone on the internet. Without limits one person (or a script) could run up the Gemini bill,
or flood the kitchen with fake orders. Three layers, all settings in .env:

1. MESSAGES: how many messages one visitor may send.
       per chat (the ?sid= link)        CHAT_LIMIT_PER_HOUR=30      CHAT_LIMIT_PER_DAY=100
       per internet address (IP)        CHAT_IP_LIMIT_PER_HOUR=120  CHAT_IP_LIMIT_PER_DAY=400   (backstop for "New chat"
                                                                      over and over; higher because a home or office
                                                                      shares one address)
       the whole site                   CHAT_GLOBAL_LIMIT_PER_DAY=0 (0 = off; a ceiling for the Gemini bill)
   One small counter per key per hour/day in `chat_limits`, raised with ONE atomic update that only matches while the
   count is below the limit (the same trick as the assistant's daily limit), so two messages at the same moment cannot
   both slip past it. MongoDB deletes old counters itself (TTL index). Internet addresses are stored only as a hash.

2. ORDERS from the chat: at most ORDER_MAX_OPEN_PER_PHONE orders still in progress for one phone number, and at most
   CHAT_MAX_ORDERS_PER_CHAT orders from one chat per day. Checked at the review step (so the customer hears it early)
   and again when the order is placed. Bookings: at most RES_MAX_ACTIVE_PER_PHONE upcoming bookings per phone.

3. "CALL TO CONFIRM": no text-message codes (those cost money). Instead a chat order is marked 📞 for staff when
       the number has never had a completed order (first-time customer)
       the number had an order rejected or cancelled in the last 30 days
       the order is worth ORDER_CALL_ABOVE_PKR or more (default 5,000)
       the number already placed 2 or more orders today
   Staff call the number before accepting; accepting a 📞 order needs "I called the customer" ticked (or
   phone_confirmed=true on the API), and who called is saved. ORDER_CALL_TO_CONFIRM=false switches the flag off.
   A flagged order is never auto-accepted (ORDER_AUTO_ACCEPT).

Every time someone hits a limit it is written once to the activity log, so the owner can see it.
"""
import hashlib
import ipaddress
from datetime import datetime, timedelta, timezone

from pymongo.errors import DuplicateKeyError

from chatbot.clock import now_pkt
from . import activity
from . import config

LIMITS = "chat_limits"
CUSTOMER_SOURCES = ("chat",)                       # orders/bookings made by the public, not by staff


class LimitReached(Exception):
    """Shown to the customer as it is."""


# ---------------------------------------------------------------- 1. messages
def ip_key(ip: str | None) -> str | None:
    """A public internet address -> a short hash. Private / local addresses (a proxy, your own PC) are not limited:
    behind a proxy every visitor would share that one address and the limit would block everybody."""
    try:
        addr = ipaddress.ip_address(str(ip or "").strip())
    except ValueError:
        return None
    if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved or addr.is_unspecified:
        return None
    return "ip:" + hashlib.sha256(f"urban-tandoor|{addr}".encode()).hexdigest()[:20]


def _keys(chat_id: str | None, ip: str | None) -> list:
    """(key, what to call it, per-hour limit, per-day limit) for every counter this message must pass."""
    keys = []
    if chat_id:
        keys.append((f"chat:{chat_id}", "this chat", config.CHAT_LIMIT_PER_HOUR, config.CHAT_LIMIT_PER_DAY))
    hashed = ip_key(ip)
    if hashed:
        keys.append((hashed, "this internet connection", config.CHAT_IP_LIMIT_PER_HOUR, config.CHAT_IP_LIMIT_PER_DAY))
    keys.append(("site", "the restaurant's chat today", 0, config.CHAT_GLOBAL_LIMIT_PER_DAY))
    return keys


def _windows(now: datetime) -> tuple:
    hour_end = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    day_end = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    return (("h", f"{now:%Y-%m-%dT%H}", hour_end), ("d", f"{now:%Y-%m-%d}", day_end))


def take_message(db, *, chat_id: str | None, ip: str | None = None, now_fn=now_pkt) -> None:
    """Count one customer message, or raise LimitReached with a friendly message. All-or-nothing: if any counter is
    full, the ones already raised for this message are lowered again."""
    now = now_fn()
    expires = datetime.now(timezone.utc) + timedelta(days=2)          # real time: MongoDB's TTL clean-up uses it
    taken = []
    for key, label, per_hour, per_day in _keys(chat_id, ip):
        for (kind, period, ends), limit in zip(_windows(now), (per_hour, per_day)):
            if limit <= 0:
                continue
            doc_id = f"{key}|{kind}|{period}"
            try:
                db[LIMITS].update_one({"_id": doc_id, "count": {"$lt": limit}},
                                      {"$inc": {"count": 1}, "$setOnInsert": {"expires_at": expires}}, upsert=True)
                taken.append(doc_id)
            except DuplicateKeyError:
                for done in taken:
                    db[LIMITS].update_one({"_id": done}, {"$inc": {"count": -1}})
                _log_once(db, doc_id, f"{label} reached {limit} messages {'this hour' if kind == 'h' else 'today'}", now)
                minutes = max(1, -int(-(ends - now).total_seconds() // 60))             # rounded up
                when = f"in about {minutes} minutes" if kind == "h" else "tomorrow"
                if key == "site":
                    raise LimitReached("Our chat is very busy today. Please call the restaurant to order, or try again "
                                       "tomorrow.")
                raise LimitReached(f"You've sent a lot of messages {'in the last hour' if kind == 'h' else 'today'}. "
                                   f"Please try again {when}, or call the restaurant.")


IP_TRY_WORDS = {"login": "login tries", "signup": "sign-up tries", "track": "order searches", "booking": "bookings", "suggestion": "suggestions"}


def check_ip_tries(db, *, ip: str | None, kind: str, per_hour: int, now_fn=now_pkt) -> None:
    """Raise LimitReached when this address has used up its tries of this hour; counts nothing. For things where only the
    WRONG tries are counted (with take_ip_try), so a right answer is not given either once the limit is reached."""
    hashed = ip_key(ip)
    if not hashed or per_hour <= 0:
        return
    window, period, ends = _windows(now_fn())[0]
    used = db[LIMITS].find_one({"_id": f"{kind}|{hashed}|{window}|{period}"}, {"count": 1})
    if used and used["count"] >= per_hour:
        minutes = max(1, -int(-(ends - now_fn()).total_seconds() // 60))
        raise LimitReached(f"Too many {IP_TRY_WORDS.get(kind, 'tries')} from this connection. Please try again in about "
                           f"{minutes} minutes, or call the restaurant.")


def take_ip_try(db, *, ip: str | None, kind: str, per_hour: int = 0, per_day: int = 0, now_fn=now_pkt) -> None:
    """Count one customer-app login or sign-up try from this internet address (kind = "login" / "signup"), or raise
    LimitReached. Same counters and clean-up as the message limits. Unknown and private addresses are not limited."""
    hashed = ip_key(ip)
    if not hashed:
        return
    now = now_fn()
    expires = datetime.now(timezone.utc) + timedelta(days=2)
    for (window, period, ends), limit in zip(_windows(now), (per_hour, per_day)):
        if limit <= 0:
            continue
        doc_id = f"{kind}|{hashed}|{window}|{period}"
        try:
            db[LIMITS].update_one({"_id": doc_id, "count": {"$lt": limit}},
                                  {"$inc": {"count": 1}, "$setOnInsert": {"expires_at": expires}}, upsert=True)
        except DuplicateKeyError:
            _log_once(db, doc_id, f"one internet connection reached {limit} {IP_TRY_WORDS.get(kind, kind)} "
                                  f"{'this hour' if window == 'h' else 'today'}", now, action="customer.limited")
            minutes = max(1, -int(-(ends - now).total_seconds() // 60))
            when = f"in about {minutes} minutes" if window == "h" else "tomorrow"
            raise LimitReached(f"Too many {IP_TRY_WORDS.get(kind, 'tries')} from this connection. "
                               f"Please try again {when}, or call the restaurant.")


def _log_once(db, doc_id: str, detail: str, now, action: str = "chat.limited") -> None:
    """Write the first block of each counter to the activity log, not every refused message."""
    if db[LIMITS].update_one({"_id": doc_id, "logged": {"$ne": True}}, {"$set": {"logged": True}}).modified_count:
        activity.log(db, action, by="customer (chat)", detail=detail, now=now)


# ---------------------------------------------------------------- 2. orders and bookings
def check_new_order(db, *, phone: str | None, session_id: str | None, now_fn=now_pkt) -> None:
    """Raise LimitReached when this phone already has too many orders in progress, or this chat placed too many today."""
    from .orders import OPEN_STATUSES, ORDERS
    now = now_fn()
    if phone and config.ORDER_MAX_OPEN_PER_PHONE > 0:
        open_now = list(db[ORDERS].find({"customer.phone": phone, "status": {"$in": list(OPEN_STATUSES)}},
                                        {"order_no": 1}).limit(10))
        if len(open_now) >= config.ORDER_MAX_OPEN_PER_PHONE:
            _blocked(db, f"{len(open_now)} orders already in progress for one phone number", now)
            raise LimitReached(f"This number already has {len(open_now)} orders in progress "
                               f"({', '.join(o['order_no'] for o in open_now)}). Please wait until they are ready, or "
                               "call the restaurant to add to them.")
    if session_id and config.CHAT_MAX_ORDERS_PER_CHAT > 0:
        today = db[ORDERS].count_documents({"session_id": session_id, "business_date": now.date().isoformat()})
        if today >= config.CHAT_MAX_ORDERS_PER_CHAT:
            _blocked(db, f"one chat already placed {today} orders today", now)
            raise LimitReached(f"This chat has already placed {today} orders today. Please call the restaurant for more.")


def check_new_booking(db, *, phone: str | None, now_fn=now_pkt) -> None:
    from .reservations import BOOKED, RESERVATIONS
    if not phone or config.RES_MAX_ACTIVE_PER_PHONE <= 0:
        return
    now = now_fn()
    upcoming = db[RESERVATIONS].count_documents({"guest.phone": phone, "status": BOOKED,
                                                 "start": {"$gte": now.isoformat(timespec="seconds")}})
    if upcoming >= config.RES_MAX_ACTIVE_PER_PHONE:
        _blocked(db, f"{upcoming} upcoming bookings already for one phone number", now, action="reservation.limited")
        raise LimitReached(f"This number already has {upcoming} upcoming bookings. Please call the restaurant to book more.")


def _blocked(db, detail: str, now, action: str = "order.limited") -> None:
    activity.log(db, action, by="customer (chat)", detail=detail, now=now)


# ---------------------------------------------------------------- 3. call to confirm
def known_customer(db, phone: str | None) -> bool:
    """Somebody with a finished order from this number before."""
    from .orders import COMPLETED, ORDERS
    return bool(phone) and db[ORDERS].find_one({"customer.phone": phone, "status": COMPLETED}, {"_id": 1}) is not None


def call_reasons(db, *, phone: str | None, total_pkr, now_fn=now_pkt) -> list:
    """Why staff should phone the customer before cooking ([] = no need)."""
    if not config.ORDER_CALL_TO_CONFIRM or not phone:
        return []
    from .orders import CANCELLED, ORDERS, REJECTED
    now = now_fn()
    reasons = []
    if not known_customer(db, phone):
        reasons.append("first order from this number")
    month_ago = (now - timedelta(days=30)).date().isoformat()
    if db[ORDERS].find_one({"customer.phone": phone, "status": {"$in": [REJECTED, CANCELLED]},
                            "business_date": {"$gte": month_ago}}, {"_id": 1}):
        reasons.append("an order from this number was rejected or cancelled in the last 30 days")
    if config.ORDER_CALL_ABOVE_PKR > 0 and float(total_pkr or 0) >= config.ORDER_CALL_ABOVE_PKR:
        reasons.append(f"large order (PKR {float(total_pkr):,.0f})")
    if db[ORDERS].count_documents({"customer.phone": phone, "business_date": now.date().isoformat()}) >= 2:
        reasons.append("this number already ordered twice today")
    return reasons
