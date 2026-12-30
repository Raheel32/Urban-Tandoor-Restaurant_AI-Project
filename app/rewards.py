"""
THE STAMP CARD, REFER A FRIEND AND THE WHEEL (docs/STAMP_CARD.md). Built on the loyalty points of app/loyalty.py: there is ONE
balance and ONE counter, so nothing can disagree.

STAMP CARD   a stamp = an order that counts for the "every 10th order" bonus. The card draws that counter; a full card is the bonus.
    app #/card ──► QR with a code that lives 5 minutes ──► staff scan it on the bill (Bills > Scan stamp card) ──►
    loyalty.link_bill(): the bill's orders now belong to this member and earn points and stamps like any other.
    The code proves "this phone is here now": a photo of it is worth nothing after a few minutes.

REFER A FRIEND   #/r/<code> ──► the friend makes an account ──► their first COMPLETED order that counts ──► one extra stamp for both.
    Nothing is given for signing up alone, for one's own number, for a number that has ordered before, or twice for one friend
    (also not after deleting the account and joining again: a scrambled form of the number is remembered for a year);
    one member is rewarded for at most REFERRAL_MAX_PER_MONTH friends in 30 days.

THE WHEEL    one spin per completed order that counts; the server picks the prize (points), never the phone. Every spin wins.
    OFF until the restaurant switches it on (Customers > Loyalty): see docs/STAMP_CARD.md about Pakistan's law on prize draws.

    member_codes   {_id: "K7PQ2MXD", phone, expires, expires_at (a Date: MongoDB deletes it)}
    referrals      {_id: the friend's phone, by, status: waiting | done | capped, at, done_at, order_no}
    spins          {_id: order_no, phone, points, at}
    customers.ref_code
    past_members   {_id: the scrambled number of a deleted account that had ordered, until (a Date: MongoDB deletes it)}
"""
import hashlib
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone

from pymongo.errors import DuplicateKeyError

from chatbot.clock import now_pkt
from . import activity, config, loyalty, menu_settings
from .common import iso
from .money import money

log = logging.getLogger("urban_tandoor.rewards")
CODES, REFERRALS, SPINS, PAST = "member_codes", "referrals", "spins", "past_members"
PAST_DAYS = 365
LETTERS = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"          # no 0/O, 1/I/L: the code may be read out and typed
PREFIX = "UT-"
CODE_SECONDS, RENEW_BEFORE = 300, 90
WAITING, DONE, CAPPED = "waiting", "done", "capped"
_random = secrets.SystemRandom()


class RewardError(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def _code(length: int) -> str:
    return "".join(secrets.choice(LETTERS) for _ in range(length))


def _tidy(text) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper()[:60])


# ---------------------------------------------------------------- switches (Customers > Loyalty)
def referral_on(db) -> bool:
    return loyalty.is_on(db) and menu_settings._get(db, "referral_on", config.REFERRAL_ENABLED)


def spin_on(db) -> bool:
    return loyalty.is_on(db) and bool(config.SPIN_PRIZES) and menu_settings._get(db, "spin_on", config.SPIN_ENABLED)


def switch(db, what: str, on: bool, *, by: str) -> bool:
    if what not in ("referral", "spin"):
        raise RewardError("Unknown switch.", 422)
    label = "Refer a friend" if what == "referral" else "The wheel after an order"
    return menu_settings._set(db, f"{what}_on", bool(on), by=by, detail=f"{label}: {'on' if on else 'off'}")


# ---------------------------------------------------------------- the QR code of a member
def member_code(db, phone: str, now_fn=now_pkt) -> dict:
    """{"code": "UT-K7PQ2MXD", "seconds": 300}. A code that is still good for a while is used again."""
    now = now_fn()
    found = db[CODES].find_one({"phone": phone, "expires": {"$gt": iso(now + timedelta(seconds=RENEW_BEFORE))}})
    if not found:
        found = {"_id": _code(8), "phone": phone, "expires": iso(now + timedelta(seconds=CODE_SECONDS)),
                 "expires_at": datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(seconds=CODE_SECONDS)}      # real time: TTL
        db[CODES].insert_one(found)
    return {"code": PREFIX + found["_id"], "seconds": int((datetime.fromisoformat(found["expires"]) - now).total_seconds())}


def phone_of_code(db, code, now_fn=now_pkt) -> str:
    """The member whose card was scanned (or whose code was typed), or RewardError."""
    text = _tidy(code)
    text = text[2:] if len(text) == 10 and text.startswith("UT") else text
    found = db[CODES].find_one({"_id": text}) if len(text) == 8 else None
    if found is None or found["expires"] <= iso(now_fn()):
        raise RewardError("This stamp card code is not valid any more. Ask the guest to open the card again: a new code appears.", 404)
    return found["phone"]


# ---------------------------------------------------------------- refer a friend
def referral_code(db, phone: str) -> str | None:
    """The member's own code for the link. Made once."""
    doc = db["customers"].find_one({"_id": phone}, {"ref_code": 1})
    if doc is None:
        return None
    for _ in range(5):
        if doc.get("ref_code"):
            return doc["ref_code"]
        try:
            db["customers"].update_one({"_id": phone, "ref_code": {"$exists": False}}, {"$set": {"ref_code": _code(6)}})
        except DuplicateKeyError:                               # somebody else has this code already: another one
            pass
        doc = db["customers"].find_one({"_id": phone}, {"ref_code": 1}) or {}
    return doc.get("ref_code")


def _scrambled(phone: str) -> str:
    return hashlib.sha256(f"urban-tandoor|member|{phone}".encode()).hexdigest()


def _known_guest(db, phone: str) -> bool:
    """This number has ordered before: in the app, on WhatsApp, at the counter, or with an account that was deleted."""
    return bool(db["orders"].find_one({"$or": [{"customer.phone": phone}, {"customer_account": phone}, {"points_phone": phone}],
                                       "status": "COMPLETED"}, {"_id": 1})
                or loyalty.stamps(db[loyalty.ACCOUNTS].find_one({"_id": phone})) > 0 or db[PAST].find_one({"_id": _scrambled(phone)}, {"_id": 1}))


def joined_with(db, phone: str, code, now_fn=now_pkt) -> bool:
    """A new account was made through a friend's link. Never stops the sign-up: a code that does not count is ignored."""
    text = _tidy(code)
    if len(text) != 6 or not referral_on(db):
        return False
    try:
        friend_of = db["customers"].find_one({"ref_code": text}, {"_id": 1})
        if friend_of is None or friend_of["_id"] == phone:
            return False
        if _known_guest(db, phone):
            return False                                        # not a new guest: they have eaten here before
        db[REFERRALS].insert_one({"_id": phone, "by": friend_of["_id"], "status": WAITING, "at": iso(now_fn())})
        return True
    except DuplicateKeyError:
        return False
    except Exception:
        log.exception("A referral was not saved")
        return False


def first_order_done(db, phone: str, order_no: str, *, by: str = "system", now_fn=now_pkt) -> bool:
    """Called by loyalty.settle() for an order that counts. Gives both their stamp, once: only the caller who moves the
    referral from "waiting" goes on."""
    if not db[REFERRALS].find_one({"_id": phone, "status": WAITING}, {"_id": 1}) or not referral_on(db):
        return False
    now = now_fn()
    ref = db[REFERRALS].find_one_and_update({"_id": phone, "status": WAITING},
                                            {"$set": {"status": DONE, "done_at": iso(now), "order_no": order_no}})
    if ref is None:
        return False
    loyalty.add_stamp(db, phone, now=now, by=by)
    since = iso(now - timedelta(days=30))
    given = db[REFERRALS].count_documents({"by": ref["by"], "status": DONE, "done_at": {"$gte": since}})     # this one included
    if given > config.REFERRAL_MAX_PER_MONTH:
        db[REFERRALS].update_one({"_id": phone}, {"$set": {"status": CAPPED}})
        activity.log(db, "loyalty.referral_limit", by="system", now=now,
                     detail=f"{loyalty.mask_phone(ref['by'])}: more than {config.REFERRAL_MAX_PER_MONTH} friends in 30 days")
    elif db["customers"].find_one({"_id": ref["by"]}, {"_id": 1}):
        loyalty.add_stamp(db, ref["by"], now=now, by=by)
    return True


def first_order_undone(db, phone: str, order_no: str, *, by: str = "system", now_fn=now_pkt) -> None:
    """The bill of that first order was voided: both stamps go back, and the friend's next order that counts gives them again."""
    ref = db[REFERRALS].find_one_and_update({"_id": phone, "order_no": order_no, "status": {"$in": [DONE, CAPPED]}},
                                            {"$set": {"status": WAITING}, "$unset": {"done_at": "", "order_no": ""}})
    if ref is None:
        return
    loyalty.add_stamp(db, phone, -1, now=now_fn(), by=by)
    if ref["status"] == DONE and db["customers"].find_one({"_id": ref.get("by")}, {"_id": 1}):
        loyalty.add_stamp(db, ref["by"], -1, now=now_fn(), by=by)


# ---------------------------------------------------------------- the wheel
def spin_order(db, phone: str, now_fn=now_pkt) -> str | None:
    """The newest order of this member that still has a spin, or None."""
    if not spin_on(db):
        return None
    since = iso(now_fn() - timedelta(days=config.SPIN_DAYS))
    mine = db["orders"].find({"$or": [{"customer_account": phone}, {"points_phone": phone}], "status": "COMPLETED",
                              "stamp": True, "completed_at": {"$gte": since}}, {"subtotal_pkr": 1}).sort("completed_at", -1).limit(20)
    counts = [o["_id"] for o in mine if money(o["subtotal_pkr"]) >= money(config.LOYALTY_BONUS_MIN_ORDER_PKR)]
    used = {s["_id"] for s in db[SPINS].find({"_id": {"$in": counts}}, {"_id": 1})}
    return next((no for no in counts if no not in used), None)


def prizes() -> list:
    return [p for p, _ in config.SPIN_PRIZES]


def spin(db, phone: str, now_fn=now_pkt) -> dict:
    """One spin for the newest order that has one. The order number is the _id, so an order can never be spun twice."""
    order_no = spin_order(db, phone, now_fn)
    if order_no is None:
        raise RewardError("There is no spin right now. You get one with every completed order.")
    points, now = _random.choices(prizes(), weights=[w for _, w in config.SPIN_PRIZES])[0], now_fn()
    try:
        db[SPINS].insert_one({"_id": order_no, "phone": phone, "points": points, "at": iso(now)})
    except DuplicateKeyError:
        raise RewardError("This spin was just used.")
    try:
        loyalty.add_points(db, phone, points, kind=loyalty.SPIN, now=now, by="customer (app)", order_no=order_no)
    except Exception:
        db[SPINS].delete_one({"_id": order_no})                 # not paid out: the guest keeps the spin
        raise
    return {"points": points, "order_no": order_no}


# ---------------------------------------------------------------- what the app and staff see
def card(db, phone: str, now_fn=now_pkt) -> dict:
    """Everything the stamp card screen draws."""
    out = {"loyalty": loyalty.customer_view(db, phone), "member": member_code(db, phone, now_fn) if loyalty.is_on(db) else None,
           "referral": None, "spin": None}
    if referral_on(db):
        code = referral_code(db, phone)
        out["referral"] = {"code": code, "link": f"{config.CUSTOMER_APP_URL}/#/r/{code}",
                           "waiting": db[REFERRALS].count_documents({"by": phone, "status": WAITING}),
                           "done": db[REFERRALS].count_documents({"by": phone, "status": DONE})}
    if spin_on(db):
        out["spin"] = {"ready": spin_order(db, phone, now_fn) is not None, "prizes": sorted(set(prizes()))}
    return out


def overview(db, days: int, now) -> dict:
    since, rows = iso(now - timedelta(days=int(days))), config.SPIN_PRIZES
    total = sum(w for _, w in rows)
    return {"referral_on": referral_on(db), "friends": db[REFERRALS].count_documents({"status": {"$in": [DONE, CAPPED]}, "done_at": {"$gte": since}}),
            "friends_waiting": db[REFERRALS].count_documents({"status": WAITING}), "spin_on": spin_on(db),
            "spins": db[SPINS].count_documents({"at": {"$gte": since}}), "prizes": sorted(set(prizes())),
            "spin_average": round(sum(p * w for p, w in rows) / total, 1) if total else 0}


def forget(db, phone: str) -> None:
    """The account was deleted. Called before loyalty.forget()."""
    if _known_guest(db, phone):
        db[PAST].update_one({"_id": _scrambled(phone)}, {"$set": {"until": datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=PAST_DAYS)}},
                            upsert=True)
    db[CODES].delete_many({"phone": phone})
    db[REFERRALS].delete_many({"$or": [{"_id": phone}, {"by": phone}]})
    db[SPINS].update_many({"phone": phone}, {"$unset": {"phone": ""}})
