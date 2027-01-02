"""
PROMO CODES such as EID10 (docs/PROMO_CODES.md). Permission "store.manage" makes them.

    customer types the code at checkout (or tells the chat) ──► the summary shows the discount ──► kept on the order ──►
    the bill gets it as its discount by itself.        At the counter staff type the code on the bill.

* A code is used up when the order is SENT, not when it is typed. A cancelled or refused order gives it back.
* `max_uses` and "once per customer" are counted in one step in the database, so two people cannot both take the last one.
  Once per customer goes by the phone number: somebody with a second number can use it again.
* A bill has ONE discount: a manager's discount replaces the code and the other way round.
* Codes are never listed to customers or told by the AI: whoever has one, types it.

    promo_codes   {_id: "EID10", kind, value, most, min_order, start, until, max_uses, once, types, branch_ids, on, used}
    promo_uses    {_id: "EID10:+92..." or "EID10:<random>", code, phone, order_no | bill_no, amount, at}
"""
import re
import secrets
from datetime import date as Date

from pymongo.errors import DuplicateKeyError

from chatbot.clock import now_pkt
from . import activity
from .common import clean, iso
from .money import money, out

CODES, USES = "promo_codes", "promo_uses"
MAX_PERCENT, MAX_AMOUNT, MAX_CODES = 50, 20_000, 100
TYPES = {"pickup": "Pickup", "delivery": "Delivery", "dine_in": "Dine-in"}
UNKNOWN = "This code is not valid."


class PromoError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def clean_code(text) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper())[:20]


# ---------------------------------------------------------------- the restaurant
def _limit(value, what: str, most: int):
    if value in (None, "", 0, "0"):
        return None
    try:
        n = money(value)
    except ValueError:
        raise PromoError(f"{what}: type a number.")
    if not 0 < n <= most:
        raise PromoError(f"{what}: between 1 and {most:,}.")
    return out(n)


def save(db, *, code, kind, value, most=None, min_order=None, start=None, until=None, max_uses=None, once=True, types=None, branch_ids=None,
         on=True, new: bool, by: str, now_fn=now_pkt) -> dict:
    key, now = clean_code(code), now_fn()
    if len(key) < 3:
        raise PromoError("A code has 3 to 20 letters and numbers, for example EID10.")
    old = db[CODES].find_one({"_id": key})
    if new and old:
        raise PromoError(f"The code {key} already exists.", 409)
    if not new and not old:
        raise PromoError("This code was not found.", 404)
    if new and db[CODES].count_documents({}) >= MAX_CODES:
        raise PromoError(f"At most {MAX_CODES} codes.", 409)
    if kind not in ("percent", "amount"):
        raise PromoError("Choose percent or amount.")
    worth = _limit(value, "Percent off" if kind == "percent" else "PKR off", MAX_PERCENT if kind == "percent" else MAX_AMOUNT)
    if worth is None:
        raise PromoError("Type how much the code gives.")
    dates = {}
    for name, given in (("start", start), ("until", until)):
        try:
            dates[name] = Date.fromisoformat(str(given)).isoformat() if given else None
        except ValueError:
            raise PromoError("Dates must look like 2026-12-31.")
    if dates["start"] and dates["until"] and dates["until"] < dates["start"]:
        raise PromoError("The last day is before the first day.")
    least = _limit(min_order, "Smallest order", 1_000_000)
    if kind == "amount" and (least or 0) < worth * 2:
        raise PromoError(f"With PKR {worth:,} off, the smallest order must be at least PKR {out(money(worth) * 2):,}. Otherwise the food is nearly free.")
    uses = _limit(max_uses, "How many times", 1_000_000)
    kinds = [t for t in types or [] if t in TYPES]
    doc = {"kind": kind, "value": worth, "most": _limit(most, "At most PKR off", MAX_AMOUNT) if kind == "percent" else None, "min_order": least, **dates,
           "max_uses": int(uses) if uses else None, "once": bool(once), "types": kinds if 0 < len(kinds) < len(TYPES) else [],
           "branch_ids": list(branch_ids or []), "on": bool(on), "updated_at": iso(now), "updated_by": by}
    if new:
        try:
            db[CODES].insert_one({"_id": key, **doc, "used": 0, "created_at": iso(now)})
        except DuplicateKeyError:
            raise PromoError(f"The code {key} already exists.", 409)
    else:
        db[CODES].update_one({"_id": key}, {"$set": doc})
    activity.log(db, "promo.saved", by=by, ref=key, now=now, detail=f"{key}: {text(doc)}, {'on' if on else 'off'}")
    return db[CODES].find_one({"_id": key})


def text(doc: dict) -> str:
    return f"{doc['value']:g}% off" + (f", at most PKR {doc['most']:,}" if doc.get("most") else "") if doc["kind"] == "percent" else f"PKR {doc['value']:,} off"


def overview(db, now) -> list:
    given: dict = {}
    for u in db[USES].find({}, {"code": 1, "amount": 1}):
        given[u["code"]] = given.get(u["code"], money(0)) + money(u["amount"])
    today = now.date().isoformat()
    return [{**{k: v for k, v in d.items() if k != "_id"}, "code": d["_id"], "text": text(d), "given": out(given.get(d["_id"], 0)),
             "state": "Off" if not d["on"] else "Over" if d.get("until") and d["until"] < today else "Used up" if d.get("max_uses") and d["used"] >= d["max_uses"]
             else "Later" if d.get("start") and d["start"] > today else "On"} for d in db[CODES].find({}).sort([("created_at", -1), ("_id", 1)])]


# ---------------------------------------------------------------- using one
def any_now(db, *, branch_id: str, order_type: str, now) -> bool:
    """Is some code valid here today? Then the chat asks "do you have a promo code?". It never says which."""
    today = now.date().isoformat()
    return any((not d["branch_ids"] or branch_id in d["branch_ids"]) and (not d["types"] or order_type in d["types"])
               and (d.get("start") or "") <= today and (d.get("until") or "9999") >= today
               and not (d.get("max_uses") and d["used"] >= d["max_uses"]) for d in db[CODES].find({"on": True}))


def check(db, code, *, branch_id: str, order_type: str, subtotal, phone: str | None, now) -> dict:
    """{"code", "amount", "text"} when the code can be used on this order now. Writes nothing."""
    key, today, food = clean_code(code), now.date().isoformat(), money(subtotal)
    d = db[CODES].find_one({"_id": key}) if key else None
    if d is None or not d["on"] or (d["branch_ids"] and branch_id not in d["branch_ids"]):
        raise PromoError(UNKNOWN, 404)
    if d.get("start") and d["start"] > today:
        raise PromoError(f"The code {key} starts on {d['start']}.", 409)
    if d.get("until") and d["until"] < today:
        raise PromoError(f"The code {key} is over.", 409)
    if d["types"] and order_type not in d["types"]:
        raise PromoError(f"The code {key} is only for {' and '.join(TYPES[t].lower() for t in d['types'])}.", 409)
    if d.get("min_order") and food < money(d["min_order"]):
        raise PromoError(f"The code {key} needs food for PKR {d['min_order']:,} or more.", 409)
    if d.get("max_uses") and d["used"] >= d["max_uses"]:
        raise PromoError(f"The code {key} is used up.", 409)
    if d["once"]:
        if not phone:
            raise PromoError(f"The code {key} is once per customer, so it needs a phone number.", 409)
        if db[USES].find_one({"_id": f"{key}:{phone}"}, {"_id": 1}):
            raise PromoError(f"The code {key} was already used with this phone number.", 409)
    amount = money(food * money(d["value"]) / 100).quantize(money(1).to_integral_value()) if d["kind"] == "percent" else money(d["value"])
    if d.get("most"):
        amount = min(amount, money(d["most"]))
    if amount <= 0 or amount >= food:
        raise PromoError(UNKNOWN, 409)
    return {"code": key, "amount": out(amount), "text": text(d)}


def take(db, promo: dict, *, phone: str | None, now) -> str:
    """Use it up, now. Returns the id of the use: give_back(id) undoes it."""
    d = db[CODES].find_one({"_id": promo["code"]})
    if d is None:
        raise PromoError(UNKNOWN, 404)
    use = f"{d['_id']}:{phone}" if d["once"] and phone else f"{d['_id']}:{secrets.token_hex(6)}"
    try:
        db[USES].insert_one({"_id": use, "code": d["_id"], "phone": phone, "amount": promo["amount"], "at": iso(now)})
    except DuplicateKeyError:
        raise PromoError(f"The code {d['_id']} was already used with this phone number.", 409)
    room = {"$or": [{"max_uses": None}, {"$expr": {"$lt": ["$used", "$max_uses"]}}]}
    if db[CODES].update_one({"_id": d["_id"], "on": True, **room}, {"$inc": {"used": 1}}).modified_count != 1:
        db[USES].delete_one({"_id": use})
        raise PromoError(f"The code {d['_id']} is used up.", 409)
    return use


def give_back(db, use_id: str | None) -> None:
    if not use_id:
        return
    use = db[USES].find_one_and_delete({"_id": use_id})
    if use:                                                    # only the first one to undo it lowers the counter
        db[CODES].update_one({"_id": use["code"]}, {"$inc": {"used": -1}})


def use_on_bill(db, bill_no: str, code, *, phone: str | None, by: str, now_fn=now_pkt) -> dict:
    """At the counter: the guest shows a code, staff type it. No manager is needed: the restaurant made the code."""
    from . import bills
    bill, now = bills.get_bill(db, bill_no), now_fn()
    if bill["status"] != bills.UNPAID or bill.get("payments"):
        raise PromoError("A code can only be used before the first payment.", 409)
    if bill.get("discount"):
        raise PromoError("This bill already has a discount. Remove it first.", 409)
    if bill.get("channel"):
        raise PromoError("Our codes do not count for Foodpanda orders.", 409)
    orders = list(db["orders"].find({"_id": {"$in": bill["order_nos"]}}, {"customer.phone": 1}))
    phone = phone or next((o["customer"].get("phone") for o in orders if o["customer"].get("phone")), None)
    promo = check(db, code, branch_id=bill["branch_id"], order_type=bill["order_types"][0], subtotal=bill["subtotal"], phone=phone, now=now)
    use = take(db, promo, phone=phone, now=now)
    try:
        saved = bills.apply_credit_discount(db, bill_no, amount=promo["amount"], reason=f"Code {promo['code']}", approved_by="promo code", by=by,
                                            promo_use=use, now_fn=now_fn)
    except Exception:
        give_back(db, use)
        raise
    db[USES].update_one({"_id": use}, {"$set": {"bill_no": bill_no}})
    return saved
