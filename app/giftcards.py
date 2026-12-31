"""
GIFT CARDS (docs/GIFT_CARDS.md). Sold at the counter ("giftcards.sell"), used like money on a bill at any branch.

    sold: PKR 2,000 comes in ──► NOT a sale yet, the restaurant owes food ──► used on a bill: now it is a sale ("Gift card")

* Cash for a card goes into today's drawer as "cash in". Card and online payments are only written down with their number.
* The code is like cash. Only its hash is kept, so nobody (also not staff or a thief of the database) can list the codes. It is
  shown once, when the card is made. A lost code gets a NEW code with a manager's approval; the old one stops working.
* Money leaves a card in one step of the database, only if it is still there: a card can never be used twice.
* A voided bill puts its amount back on the card. Cards do not expire and are not paid out in cash.

    gift_cards   {_id: "GC-2026-000001", code_hash, last4, branch_id, value, balance, status, ..., moves: [{at, kind, amount, bill_no, by}]}
"""
import hashlib
import re
import secrets

from chatbot.clock import now_pkt
from . import activity, days
from .common import clean, iso
from .money import clean_reason, money, out
from .numbering import insert_numbered

CARDS = "gift_cards"
LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"                      # no I, L, O, 0, 1: they look alike
MAKING, ACTIVE, CANCELLED, MIN_VALUE, MAX_VALUE = "MAKING", "ACTIVE", "CANCELLED", 500, 50_000
PAID_WITH = {"cash": "Cash", "card": "Card", "online": "Online transfer"}


class GiftCardError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _tidy(code) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(code or "").upper()).removeprefix("GIFT")


def _hash(code) -> str:
    return hashlib.sha256(f"urban-tandoor|gift|{_tidy(code)}".encode()).hexdigest()


def _new_code() -> tuple:
    raw = "".join(secrets.choice(LETTERS) for _ in range(12))        # about 59 bits: cannot be guessed
    return f"GIFT-{raw[:4]}-{raw[4:8]}-{raw[8:]}", raw[-4:]


def sell(db, *, branch_id: str, value, method, reference=None, buyer=None, for_name=None, message=None, client_key=None, by: str, now_fn=now_pkt) -> dict:
    """-> the card, with its "code": the only time it can be read."""
    now = now_fn()
    try:
        amount = money(value or 0)
    except ValueError:
        raise GiftCardError("Type the amount as a number.")
    if not MIN_VALUE <= amount <= MAX_VALUE or amount != amount.to_integral_value():
        raise GiftCardError(f"A gift card is between PKR {MIN_VALUE:,} and PKR {MAX_VALUE:,}, in whole rupees.")
    if method not in PAID_WITH:
        raise GiftCardError("Choose how the guest paid: cash, card or online.")
    key = f"{branch_id}:{clean(client_key, 60)}" if client_key else None
    if key and db[CARDS].find_one({"client_key": key}):
        raise GiftCardError("This card was already made. Find it in the list; New code gives it a new code.", 409)
    day = days.require_open_day(db, branch_id)
    code, last4 = _new_code()
    doc = {"code_hash": _hash(code), "last4": last4, "branch_id": branch_id, "value": out(amount), "balance": out(amount), "status": MAKING,
           "method": method, "reference": clean(reference, 80) or None, "buyer": clean(buyer, 60) or None, "for_name": clean(for_name, 60) or None,
           "message": clean(message, 140) or None, "day_no": day["day_no"], "month": now.date().isoformat()[:7], "by": by, "created_at": iso(now),
           "moves": [], **({"client_key": key} if key else {})}
    insert_numbered(db, CARDS, doc, counter="gift_cards", prefix="GC", year=now.year, number_field="card_no", error_cls=lambda m: GiftCardError(m, 503))
    try:
        if method == "cash":
            days.add_cash_move(db, branch_id=branch_id, kind="IN", amount=doc["value"], reason=f"Gift card {doc['_id']}", by=by, now_fn=now_fn)
    except Exception:
        db[CARDS].delete_one({"_id": doc["_id"]})
        raise
    db[CARDS].update_one({"_id": doc["_id"]}, {"$set": {"status": ACTIVE}})
    activity.log(db, "gift.sold", by=by, branch_id=branch_id, ref=doc["_id"], now=now, detail=f"PKR {doc['value']:,}, {PAID_WITH[method].lower()}")
    return {**doc, "status": ACTIVE, "code": code}


def find(db, code) -> dict:
    """The card with this code. The message is the same for a wrong and a cancelled code."""
    card = db[CARDS].find_one({"code_hash": _hash(code), "status": ACTIVE}) if len(_tidy(code)) == 12 else None
    if card is None:
        raise GiftCardError("This gift card code is not valid. Check the letters.", 404)
    return card


def pay(db, bill_no: str, code, *, amount=None, by: str, now_fn=now_pkt) -> dict:
    """Use the card on a bill: what is left on the bill, or what is left on the card. -> the bill"""
    from . import bills
    bill, card = bills.get_bill(db, bill_no), find(db, code)
    if bill["status"] not in bills.OPEN_BILL_STATUSES or bill.get("channel") == "foodpanda":
        raise GiftCardError("This bill cannot be paid with a gift card.", 409)
    try:
        value = min(money(bill["balance"]), money(card["balance"])) if amount in (None, "") else money(amount)
    except ValueError:
        raise GiftCardError("Type the amount as a number.")
    if money(card["balance"]) <= 0:
        raise GiftCardError("This gift card is empty.", 409)
    if value <= 0 or value > money(card["balance"]) or value > money(bill["balance"]):
        raise GiftCardError(f"The card has PKR {card['balance']:,} and the bill still needs PKR {bill['balance']:,}.", 409)
    now, n = now_fn(), out(value)
    use = {"at": iso(now), "kind": "use", "amount": -n, "bill_no": bill["bill_no"], "by": by}
    r = db[CARDS].update_one({"_id": card["_id"], "status": ACTIVE, "balance": {"$gte": n}, "code_hash": card["code_hash"]},
                             {"$inc": {"balance": -n}, "$push": {"moves": use}})
    if r.modified_count != 1:
        raise GiftCardError("The card was just used somewhere else. Check it again.", 409)
    try:
        return bills.record_payment(db, bill_no, method="gift", amount=n, reference=f"{card['_id']} (…{card['last4']})", gift_card=card["_id"], by=by, now_fn=now_fn)
    except Exception:
        give_back(db, card["_id"], n, bill_no=bill["bill_no"], by=by, now_fn=now_fn)
        raise


def give_back(db, card_no: str, amount, *, bill_no: str, by: str, now_fn=now_pkt) -> None:
    n = out(amount)
    db[CARDS].update_one({"_id": card_no}, {"$inc": {"balance": n}, "$push": {
        "moves": {"at": iso(now_fn()), "kind": "back", "amount": n, "bill_no": bill_no, "by": by}}})


def _card(db, card_no) -> dict:
    card = db[CARDS].find_one({"_id": str(card_no or ""), "status": ACTIVE})
    if card is None:
        raise GiftCardError("This gift card was not found, or it is cancelled.", 404)
    return card


def new_code(db, card_no, *, branch_id: str, approved_by, by: str, now_fn=now_pkt) -> dict:
    """The guest lost the card. Needs a manager: whoever makes a new code holds the money."""
    from . import staff
    approver = staff.approver_name(db, approved_by, None, "cash_out.approve")
    card = _card(db, card_no)
    code, last4 = _new_code()
    db[CARDS].update_one({"_id": card["_id"], "status": ACTIVE}, {"$set": {"code_hash": _hash(code), "last4": last4}})
    activity.log(db, "gift.new_code", by=by, branch_id=branch_id, ref=card["_id"], now=now_fn(), detail=f"New code (approved by {approver}), PKR {card['balance']:,} left")
    return {**card, "last4": last4, "code": code}


def cancel(db, card_no, *, branch_id: str, reason, approved_by, by: str, now_fn=now_pkt) -> dict:
    """A mistake at the counter: only a card that was never used, at the branch that sold it. Cash goes back to the guest."""
    from . import staff
    card, now = _card(db, card_no), now_fn()
    if card["branch_id"] != branch_id:
        raise GiftCardError("Cancel it at the branch that sold it.", 409)
    try:
        why = clean_reason(reason, "cancellation")
    except ValueError as exc:
        raise GiftCardError(str(exc))
    approver = staff.approver_name(db, approved_by, None, "cash_out.approve")
    if card["method"] == "cash":
        days.require_open_day(db, branch_id)
    r = db[CARDS].update_one({"_id": card["_id"], "status": ACTIVE, "balance": card["value"], "moves": []},
                             {"$set": {"status": CANCELLED, "balance": 0, "cancelled": {"reason": why, "by": by, "approved_by": approver, "at": iso(now)}}})
    if r.modified_count != 1:
        raise GiftCardError("This card was already used, so it cannot be cancelled.", 409)
    if card["method"] == "cash":
        try:
            days.add_cash_move(db, branch_id=branch_id, kind="OUT", amount=card["value"], reason=f"Gift card {card['_id']} cancelled: {why}",
                               approved_by=approved_by, by=by, now_fn=now_fn)
        except Exception:                                             # not enough cash in the drawer: the card stays good
            db[CARDS].update_one({"_id": card["_id"]}, {"$set": {"status": ACTIVE, "balance": card["value"]}, "$unset": {"cancelled": ""}})
            raise
    activity.log(db, "gift.cancelled", by=by, branch_id=branch_id, ref=card["_id"], now=now, detail=f"PKR {card['value']:,}: {why} (approved by {approver})")
    return card


def public(card: dict) -> dict:
    keep = ("card_no", "last4", "value", "balance", "status", "method", "reference", "buyer", "for_name", "by", "created_at", "moves", "cancelled", "branch_id")
    return {k: card.get(k) for k in keep}


def share_text(card: dict) -> str:
    return "\n".join(x for x in (
        f"🎁 Urban Tandoor gift card: Rs {card['value']:,}", f"For {card['for_name']}" if card.get("for_name") else "", card.get("message") or "",
        "", f"Code: {card['code']}", "Show this code when you pay. Keep it safe: it works like cash.") if x or x == "").strip()


def overview(db, *, search=None, now) -> dict:
    query = {"status": {"$ne": MAKING}}
    text = clean(search, 40)
    if text:
        safe = re.escape(text)
        query["$or"] = [{k: {"$regex": safe, "$options": "i"}} for k in ("_id", "last4", "buyer", "for_name")]
    month = now.date().isoformat()[:7]
    active = list(db[CARDS].find({"status": ACTIVE}, {"balance": 1, "value": 1, "month": 1}))
    return {"rows": [public(c) for c in db[CARDS].find(query).sort("_id", -1).limit(60)], "left": out(sum((money(c["balance"]) for c in active), money(0))),
            "cards": sum(c["balance"] > 0 for c in active), "sold": out(sum((money(c["value"]) for c in active if c["month"] == month), money(0))),
            "paid_with": PAID_WITH, "min": MIN_VALUE, "max": MAX_VALUE}
