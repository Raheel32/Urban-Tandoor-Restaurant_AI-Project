"""
CUSTOMER ACCOUNTS for the customer app (see docs/APP_API.md). ONE place for the rules; the API and the staff app only call
these functions.

    customers           one document per account, _id = the phone number (+923XXXXXXXXX)
                        {name, pin_hash, pin_salt, pin_rounds, failed, locked_until, addresses: [...], created_at, ...}
    customer_sessions   login tokens. Only a SHA-256 hash of the token is stored, like staff tokens. They expire on their
                        own (30 days with "remember me", else 12 hours)

How it works
* An account is a phone number + a PIN of 4-6 digits that the customer chooses. No text-message codes (they cost money),
  so we cannot PROVE someone owns a number. That decides two rules:
    - an account only shows orders that were placed WHILE LOGGED IN to it (orders.customer_account). Somebody who signs up
      with another person's number sees nothing that person ordered before;
    - if a number is already taken, only the restaurant can help (staff call the number and reset the PIN).
* The PIN is never stored, only PBKDF2-HMAC-SHA256(PIN, random salt) - the same code as staff PINs (app/staff.py).
* CUSTOMER_MAX_FAILED_LOGINS wrong PINs in a row pause logins to that account for CUSTOMER_LOCK_MINUTES, and every internet
  address has a login-try and sign-up limit (app/abuse.py), so PINs cannot be guessed quickly.
* Up to CUSTOMER_MAX_ADDRESSES delivery addresses are kept, newest first. A delivery placed while logged in saves its
  address automatically.
* "Forget me" deletes the account and its logins. The orders themselves stay (the restaurant must keep its sales records),
  they are just no longer linked to an account.
"""
import hashlib
import hmac
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone

from chatbot.clock import now_pkt
from . import activity
from . import config
from .common import clean, iso
from .orders import ORDERS, mask_phone, normalize_phone
from .staff import hash_pin

log = logging.getLogger(__name__)

CUSTOMERS, SESSIONS = "customers", "customer_sessions"
WEAK_PINS = {"1234", "12345", "123456", "4321", "54321", "654321", "0123", "01234", "012345", "1122", "112233",
             "1212", "121212", "2580", "0852", "1010", "101010", "6969", "1004", "2000", "7777", "786", "0786"}


class CustomerError(Exception):
    """Shown to the customer (or staff) as it is. `status` is the HTTP status the API answers with."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- small helpers
def phone_of(raw) -> str:
    phone = normalize_phone(raw)
    if phone is None:
        raise CustomerError("Please enter a Pakistani mobile number such as 0300 1234567.")
    return phone


def check_new_pin(pin, phone: str = "") -> str:
    pin = str(pin if pin is not None else "").strip()
    if not pin.isdigit() or not config.CUSTOMER_PIN_MIN <= len(pin) <= config.CUSTOMER_PIN_MAX:
        raise CustomerError(f"The PIN must be {config.CUSTOMER_PIN_MIN} to {config.CUSTOMER_PIN_MAX} digits.")
    digits = [int(c) for c in pin]
    steps = {b - a for a, b in zip(digits, digits[1:])}
    if len(set(pin)) == 1 or pin in WEAK_PINS or steps in ({1}, {-1}):
        raise CustomerError("That PIN is too easy to guess. Please choose another one.")
    if phone and phone.endswith(pin):
        raise CustomerError("The PIN cannot be the end of your phone number.")
    return pin


def _pin_matches(doc: dict, pin) -> bool:
    if not doc.get("pin_hash") or pin in (None, ""):
        return False
    again = hash_pin(str(pin), bytes.fromhex(doc["pin_salt"]), int(doc["pin_rounds"]))["pin_hash"]
    return hmac.compare_digest(again, doc["pin_hash"])


def _token_id(token: str) -> str:
    return hashlib.sha256(str(token).encode()).hexdigest()


def public(doc: dict | None) -> dict | None:
    """What the customer sees about their own account (no PIN hash, no lock counters)."""
    if doc is None:
        return None
    return {"phone": doc["_id"], "phone_masked": mask_phone(doc["_id"]), "name": doc.get("name"),
            "addresses": [{k: a.get(k) for k in ("id", "label", "address", "landmark", "instructions", "area")}
                          for a in doc.get("addresses") or []],
            "created_at": doc.get("created_at")}


def get(db, phone) -> dict | None:
    p = normalize_phone(phone)
    return db[CUSTOMERS].find_one({"_id": p}) if p else None


# ---------------------------------------------------------------- sign up, log in, log out
def register(db, *, phone, name, pin, now_fn=now_pkt) -> dict:
    """Make an account. Raises CustomerError (409) when the number already has one."""
    phone = phone_of(phone)
    name = clean(name, 60)
    if not (2 <= len(name) <= 60) or not re.search(r"[^\W\d_]", name):
        raise CustomerError("Please enter your name (2 to 60 characters).")
    pin = check_new_pin(pin, phone)
    now = now_fn()
    doc = {"_id": phone, "name": name, **hash_pin(pin), "failed": 0, "locked_until": None, "addresses": [],
           "created_at": iso(now), "updated_at": iso(now), "last_login_at": iso(now)}
    if db[CUSTOMERS].find_one({"_id": phone}, {"_id": 1}):
        raise CustomerError("This number already has an account. Please log in. Forgot the PIN? Call the restaurant "
                            "and they will reset it.", 409)
    try:
        db[CUSTOMERS].insert_one(doc)
    except Exception as exc:                              # two sign-ups at the same moment: the second one loses
        if "duplicate" in str(exc).lower():
            raise CustomerError("This number already has an account. Please log in.", 409)
        raise
    from . import loyalty
    loyalty.lock_for_new_account(db, phone)               # points earned on WhatsApp wait for a WhatsApp message
    activity.log(db, "customer.registered", by="customer (app)", ref=mask_phone(phone), now=now)
    return doc


def verify(db, phone, pin, *, now_fn=now_pkt) -> dict:
    """Phone + PIN -> the account document, or CustomerError. Counts wrong PINs and pauses the account."""
    now = now_fn()
    p = normalize_phone(phone)
    doc = db[CUSTOMERS].find_one({"_id": p}) if p else None
    if doc is None:
        _pin_matches({"pin_hash": "00", "pin_salt": "00", "pin_rounds": config.STAFF_PIN_ROUNDS}, pin or "x")  # same time
        raise CustomerError("Wrong phone number or PIN.", 401)
    if doc.get("locked_until") and doc["locked_until"] > iso(now):
        until = datetime.fromisoformat(doc["locked_until"])
        raise CustomerError(f"Too many wrong PINs. Logins to this account are paused until {until:%H:%M}. "
                            "Forgot the PIN? Call the restaurant.", 423)
    if not _pin_matches(doc, pin):
        failed = int(doc.get("failed") or 0) + 1
        left = config.CUSTOMER_MAX_FAILED_LOGINS - failed
        update: dict = {"failed": failed}
        if left <= 0:
            update = {"failed": 0, "locked_until": iso(now + timedelta(minutes=config.CUSTOMER_LOCK_MINUTES))}
        db[CUSTOMERS].update_one({"_id": p}, {"$set": update})
        activity.log(db, "customer.login_failed", by="customer (app)", ref=mask_phone(p),
                     detail="account paused" if left <= 0 else f"wrong PIN ({failed})", now=now)
        if left <= 0:
            raise CustomerError(f"Too many wrong PINs. Logins to this account are paused for "
                                f"{config.CUSTOMER_LOCK_MINUTES} minutes. Forgot the PIN? Call the restaurant.", 423)
        raise CustomerError(f"Wrong phone number or PIN. {left} {'try' if left == 1 else 'tries'} left before logins "
                            f"are paused for {config.CUSTOMER_LOCK_MINUTES} minutes.", 401)
    db[CUSTOMERS].update_one({"_id": p}, {"$set": {"failed": 0, "locked_until": None, "last_login_at": iso(now)}})
    return doc


def issue_token(db, phone: str, *, remember: bool = False, now_fn=now_pkt) -> dict:
    token = secrets.token_urlsafe(32)
    life = timedelta(days=config.CUSTOMER_REMEMBER_DAYS) if remember else timedelta(hours=config.CUSTOMER_SESSION_HOURS)
    now = now_fn()
    db[SESSIONS].insert_one({"_id": _token_id(token), "phone": phone, "created_at": iso(now),
                             "expires": iso(now + life),
                             "expires_at": datetime.now(timezone.utc).replace(tzinfo=None) + life})   # real time: TTL
    return {"token": token, "token_type": "bearer", "expires": iso(now + life)}


def login(db, *, phone, pin, remember: bool = False, now_fn=now_pkt) -> dict:
    doc = verify(db, phone, pin, now_fn=now_fn)
    return {**issue_token(db, doc["_id"], remember=remember, now_fn=now_fn), "account": public(get(db, doc["_id"]))}


def account_for_token(db, token: str | None, *, now_fn=now_pkt) -> dict | None:
    """The account document for a login token, or None (unknown, expired or deleted)."""
    if not token or len(token) > 200:
        return None
    session = db[SESSIONS].find_one({"_id": _token_id(token)})
    if session is None or session["expires"] <= iso(now_fn()):
        return None
    return db[CUSTOMERS].find_one({"_id": session["phone"]})


def logout(db, token: str) -> None:
    db[SESSIONS].delete_one({"_id": _token_id(token)})


def change_pin(db, phone: str, old_pin, new_pin, *, now_fn=now_pkt) -> None:
    doc = verify(db, phone, old_pin, now_fn=now_fn)
    new_pin = check_new_pin(new_pin, doc["_id"])
    db[CUSTOMERS].update_one({"_id": doc["_id"]}, {"$set": {**hash_pin(new_pin), "updated_at": iso(now_fn())}})


# ---------------------------------------------------------------- addresses
def remember_address(db, phone: str, *, address, landmark=None, instructions=None, label=None, area=None,
                     now_fn=now_pkt) -> list:
    """Save (or move to the top) a delivery address. The oldest is dropped beyond CUSTOMER_MAX_ADDRESSES."""
    address = clean(address, 250)
    if len(address) < 10:
        raise CustomerError("Please give the full delivery address (house/flat, street, block and area).")
    doc = db[CUSTOMERS].find_one({"_id": phone}, {"addresses": 1})
    if doc is None:
        raise CustomerError("Account not found.", 404)
    old = doc.get("addresses") or []
    same = next((a for a in old if a["address"].lower() == address.lower()), None)
    entry = {"id": same["id"] if same else secrets.token_hex(4), "address": address,
             "label": clean(label, 30) or (same or {}).get("label") or None,
             "landmark": clean(landmark, 120) or (same or {}).get("landmark") or None,
             "instructions": clean(instructions, 200) or (same or {}).get("instructions") or None,
             "area": clean(area, 60) or (same or {}).get("area") or None,          # the delivery area (app/delivery.py)
             "used_at": iso(now_fn())}
    kept = [entry] + [a for a in old if a is not same]
    kept = kept[:max(1, config.CUSTOMER_MAX_ADDRESSES)]
    db[CUSTOMERS].update_one({"_id": phone}, {"$set": {"addresses": kept, "updated_at": iso(now_fn())}})
    return kept


def remove_address(db, phone: str, address_id: str) -> list:
    doc = db[CUSTOMERS].find_one({"_id": phone}, {"addresses": 1}) or {}
    kept = [a for a in doc.get("addresses") or [] if a["id"] != str(address_id)]
    if len(kept) == len(doc.get("addresses") or []):
        raise CustomerError("That address was not found.", 404)
    db[CUSTOMERS].update_one({"_id": phone}, {"$set": {"addresses": kept}})
    return kept


def address(db, phone: str, address_id: str) -> dict:
    doc = db[CUSTOMERS].find_one({"_id": phone}, {"addresses": 1}) or {}
    found = next((a for a in doc.get("addresses") or [] if a["id"] == str(address_id)), None)
    if found is None:
        raise CustomerError("That saved address was not found.", 404)
    return found


# ---------------------------------------------------------------- orders
def past_orders(db, phone: str, limit: int = 10) -> list:
    """Orders placed while logged in to this account, newest first (raw order documents)."""
    return list(db[ORDERS].find({"customer_account": phone}).sort("_id", -1).limit(max(1, min(int(limit), 50))))


def owns_order(db, phone: str, order_no: str) -> bool:
    return bool(db[ORDERS].find_one({"_id": str(order_no or "").strip().upper(), "customer_account": phone}, {"_id": 1}))


# ---------------------------------------------------------------- forget me, and what staff can do
def _delete(db, phone: str) -> None:
    from . import loyalty, marketing, rewards, suggestions   # the offers consent, points, friend link and codes go too
    marketing.forget(db, phone)
    rewards.forget(db, phone)                              # before the points: it looks if this number has ordered
    loyalty.forget(db, phone)
    suggestions.forget(db, phone)
    db[CUSTOMERS].delete_one({"_id": phone})
    db[SESSIONS].delete_many({"phone": phone})
    db[ORDERS].update_many({"customer_account": phone}, {"$unset": {"customer_account": ""}})


def forget(db, phone: str, pin, *, now_fn=now_pkt) -> None:
    """The customer deletes their own account (asks for the PIN again, so a borrowed phone cannot do it)."""
    doc = verify(db, phone, pin, now_fn=now_fn)
    _delete(db, doc["_id"])
    activity.log(db, "customer.deleted", by="customer (app)", ref=mask_phone(doc["_id"]), detail="Forget me",
                 now=now_fn())


def list_accounts(db, search: str | None = None, limit: int = 50) -> list:
    """For staff (customers.manage): accounts with their full number, newest first. `search` = part of a name or number."""
    query: dict = {}
    text = clean(search, 40)
    if text:
        digits = re.sub(r"\D", "", text)
        ors = [{"name": {"$regex": re.escape(text), "$options": "i"}}]
        if len(digits) >= 3:
            ors.append({"_id": {"$regex": re.escape(digits[-10:] if len(digits) > 10 else digits.lstrip("0"))}})
        query = {"$or": ors}
    rows = []
    for doc in db[CUSTOMERS].find(query).sort("created_at", -1).limit(max(1, min(int(limit), 200))):
        rows.append({"phone": doc["_id"], "name": doc.get("name"), "created_at": doc.get("created_at"),
                     "last_login_at": doc.get("last_login_at"), "locked_until": doc.get("locked_until"),
                     "addresses": len(doc.get("addresses") or []),
                     "orders": db[ORDERS].count_documents({"customer_account": doc["_id"]})})
    return rows


def new_temporary_pin() -> str:
    while True:
        pin = f"{secrets.randbelow(10 ** 6):06d}"
        try:
            return check_new_pin(pin)
        except CustomerError:
            continue


def staff_reset_pin(db, phone, *, by: str, now_fn=now_pkt) -> str:
    """Staff (after calling the number) give the customer a new 6-digit PIN. Unlocks the account and logs it out
    everywhere. Returns the new PIN: show it ONCE to the staff member, who reads it out on the phone."""
    p = phone_of(phone)
    if not db[CUSTOMERS].find_one({"_id": p}, {"_id": 1}):
        raise CustomerError("No customer account for that number.", 404)
    pin = new_temporary_pin()
    now = now_fn()
    db[CUSTOMERS].update_one({"_id": p}, {"$set": {**hash_pin(pin), "failed": 0, "locked_until": None,
                                                   "updated_at": iso(now)}})
    db[SESSIONS].delete_many({"phone": p})
    activity.log(db, "customer.pin_reset", by=by, ref=mask_phone(p), now=now)
    return pin


def staff_delete(db, phone, *, by: str, now_fn=now_pkt) -> None:
    p = phone_of(phone)
    if not db[CUSTOMERS].find_one({"_id": p}, {"_id": 1}):
        raise CustomerError("No customer account for that number.", 404)
    _delete(db, p)
    activity.log(db, "customer.deleted", by=by, ref=mask_phone(p), detail="deleted by staff", now=now_fn())
