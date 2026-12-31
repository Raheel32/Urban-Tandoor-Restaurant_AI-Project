"""
SUPPLIER PAYMENTS: what each branch still owes each supplier (docs/SUPPLIERS.md). Permission "suppliers.pay".

    a delivery is booked (Stock > Purchasing) ──► its value is owed ──► payments pay the OLDEST delivery first

* What is owed is always added up from the deliveries and the entries below; no balance is stored that could go wrong.
* Every supplier has their own number of days to pay (0 = cash on delivery). After that day the amount is "late".
* This is NOT an expense: the profit counts ingredients when they are cooked. Writing it under Expenses would count it twice.
* Money from the drawer makes a "cash out" of today's day close, with the same approval. Nothing is deleted, only cancelled.

    supplier_terms     {_id: supplier_id, days}
    supplier_entries   {_id: "SUP-2026-000001", branch_id, supplier_id, kind, amount, date, paid_from, note, status, ...}
"""
from datetime import date as Date, timedelta

from pymongo.errors import DuplicateKeyError

from chatbot.clock import now_pkt
from . import activity, days
from .common import clean, iso
from .expenses import PAID_FROM
from .money import clean_reason, money, out
from .numbering import insert_numbered

ENTRIES, TERMS = "supplier_entries", "supplier_terms"
PAY, CREDIT, CHARGE = "pay", "credit", "charge"
KINDS = {PAY: "Payment", CREDIT: "Owed less", CHARGE: "Owed more"}
ACTIVE, CANCELLED, MAX_AMOUNT, MAX_DAYS, BACK_DAYS = "ACTIVE", "CANCELLED", 20_000_000, 180, 400


class SupplierError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _supplier(db, supplier_id) -> dict:
    s = db["suppliers"].find_one({"_id": str(supplier_id or "")})
    if s is None:
        raise SupplierError("This supplier was not found.", 404)
    return s


def set_days(db, supplier_id, days_to_pay, *, branch_id: str, by: str, now_fn=now_pkt) -> dict:
    s = _supplier(db, supplier_id)
    try:
        n = int(str(days_to_pay).strip())
    except ValueError:
        raise SupplierError("Type the days as a whole number, for example 15.")
    if not 0 <= n <= MAX_DAYS:
        raise SupplierError(f"The days must be between 0 (cash on delivery) and {MAX_DAYS}.")
    db[TERMS].update_one({"_id": s["_id"]}, {"$set": {"days": n}}, upsert=True)
    activity.log(db, "supplier.days", by=by, branch_id=branch_id, ref=s["_id"], now=now_fn(), detail=f"{s['supplier_name']}: pay within {n} days")
    return {"name": s["supplier_name"], "days": n}


def account(db, branch_id: str, supplier: dict, today: Date) -> dict:
    """Everything between one branch and one supplier, with the payments put on the oldest amounts first."""
    term = (db[TERMS].find_one({"_id": supplier["_id"]}) or {}).get("days")
    entries = list(db[ENTRIES].find({"branch_id": branch_id, "supplier_id": supplier["_id"]}).sort("_id", 1))
    owed = [{"no": d["delivery_no"], "date": d["business_date"], "amount": money(d["total_value"]), "what": "Delivery"}
            for d in db["deliveries"].find({"branch_id": branch_id, "supplier_id": supplier["_id"]})]
    owed += [{"no": e["_id"], "date": e["date"], "amount": money(e["amount"]), "what": e.get("note") or KINDS[CHARGE]}
             for e in entries if e["kind"] == CHARGE and e["status"] == ACTIVE]
    owed.sort(key=lambda r: (r["date"], r["no"]))
    paid = sum((money(e["amount"]) for e in entries if e["kind"] != CHARGE and e["status"] == ACTIVE), money(0))
    rest, open_, late = paid, [], money(0)
    for r in owed:
        used = min(rest, r["amount"])
        rest -= used
        left = r["amount"] - used
        if left > 0:
            due = Date.fromisoformat(r["date"]) + timedelta(days=term) if term is not None else None
            is_late = bool(due and due < today)
            late += left if is_late else 0
            open_.append({**r, "amount": out(r["amount"]), "left": out(left), "due": due.isoformat() if due else None, "late": is_late})
    total = sum((r["amount"] for r in owed), money(0))
    keep = ("entry_no", "kind", "amount", "date", "paid_from", "note", "status", "by", "cancelled")
    return {"id": supplier["_id"], "name": supplier["supplier_name"], "days": term, "owed": out(max(total - paid, money(0))), "extra": out(rest),
            "late": out(late), "next_due": min((r["due"] for r in open_ if r["due"]), default=None), "open": open_,
            "entries": [{**{k: e.get(k) for k in keep}, "kind_text": KINDS[e["kind"]]} for e in entries[::-1][:40]]}


def add(db, *, branch_id: str, supplier_id, kind, amount, date=None, paid_from=None, note=None, client_key=None, approved_by=None, by: str,
        now_fn=now_pkt) -> dict:
    now, s = now_fn(), _supplier(db, supplier_id)
    if client_key:                                                   # the button was pressed twice: the same entry again
        client_key = f"{branch_id}:{clean(client_key, 60)}"
        old = db[ENTRIES].find_one({"client_key": client_key})
        if old:
            return old
    if kind not in KINDS:
        raise SupplierError("Choose what you want to write down.")
    try:
        value, day = money(amount or 0), Date.fromisoformat(str(date)) if date else now.date()
    except ValueError:
        raise SupplierError("Check the amount and the date.")
    if not 0 < value <= MAX_AMOUNT:
        raise SupplierError(f"The amount must be between 1 and {MAX_AMOUNT:,}.")
    if day > now.date() or day < now.date() - timedelta(days=BACK_DAYS):
        raise SupplierError("The date must be today or before (at most about a year ago).")
    why = clean(note, 200) or None
    if kind == PAY and paid_from not in PAID_FROM:
        raise SupplierError("Choose how it was paid.")
    if kind != PAY and len(why or "") < 3:
        raise SupplierError("Write why, for example: 5 kg returned, or: old debt from before the app.")
    if kind != CHARGE:
        still = money(account(db, branch_id, s, now.date())["owed"])
        if value > still:
            raise SupplierError(f"Only PKR {out(still):,} is owed to {s['supplier_name']}. Book the delivery first (Stock > Purchasing).", 409)
    move = None
    if kind == PAY and paid_from == "drawer":
        if day != now.date():
            raise SupplierError("Money from the drawer can only be written down on the same day. Choose Bank or Owner paid, or use today.")
        move = days.add_cash_move(db, branch_id=branch_id, kind="OUT", amount=out(value), reason=f"Supplier {s['supplier_name']}",
                                  approved_by=approved_by, by=by, now_fn=now_fn)
    doc = {"branch_id": branch_id, "supplier_id": s["_id"], "supplier_name": s["supplier_name"], "kind": kind, "amount": out(value),
           "date": day.isoformat(), "month": day.isoformat()[:7], "paid_from": paid_from if kind == PAY else None, "note": why, "status": ACTIVE,
           "day_no": (move or {}).get("day_no"), "by": by, "created_at": iso(now)}
    if client_key:
        doc["client_key"] = client_key
    try:
        insert_numbered(db, ENTRIES, doc, counter="supplier_entries", prefix="SUP", year=now.year, number_field="entry_no",
                        error_cls=lambda m: SupplierError(m, 503))
    except DuplicateKeyError:                                        # two presses at the very same moment
        if move:
            days.add_cash_move(db, branch_id=branch_id, kind="IN", amount=out(value), reason="Written down twice, put back", by=by, now_fn=now_fn)
        return db[ENTRIES].find_one({"client_key": client_key})
    activity.log(db, "supplier.entry", by=by, branch_id=branch_id, ref=doc["_id"], now=now,
                 detail=f"{s['supplier_name']}: {KINDS[kind].lower()} PKR {doc['amount']:,}" + (f", {PAID_FROM[paid_from].lower()}" if kind == PAY else f" ({why})"))
    return doc


def cancel(db, entry_no, *, branch_id: str, reason, by: str, now_fn=now_pkt) -> dict:
    doc, now = db[ENTRIES].find_one({"_id": str(entry_no or ""), "branch_id": branch_id}), now_fn()
    if doc is None:
        raise SupplierError("This entry was not found.", 404)
    try:
        why = clean_reason(reason, "cancellation")
    except ValueError as exc:
        raise SupplierError(str(exc))
    if doc.get("paid_from") == "drawer":
        days.require_open_day(db, branch_id)
    r = db[ENTRIES].update_one({"_id": doc["_id"], "status": ACTIVE}, {"$set": {"status": CANCELLED, "cancelled": {"reason": why, "by": by, "at": iso(now)}}})
    if r.modified_count != 1:
        raise SupplierError("This entry is already cancelled.", 409)
    if doc.get("paid_from") == "drawer":
        days.add_cash_move(db, branch_id=branch_id, kind="IN", amount=doc["amount"], reason=f"{doc['_id']} cancelled: {why}", by=by, now_fn=now_fn)
    activity.log(db, "supplier.cancelled", by=by, branch_id=branch_id, ref=doc["_id"], now=now, detail=f"{doc['supplier_name']} PKR {doc['amount']:,}: {why}")
    return db[ENTRIES].find_one({"_id": doc["_id"]})


def assign(db, delivery_no, supplier_id, *, branch_id: str, by: str, now_fn=now_pkt) -> dict:
    """A delivery that was booked without a supplier belongs to this one after all."""
    s = _supplier(db, supplier_id)
    r = db["deliveries"].update_one({"_id": str(delivery_no or ""), "branch_id": branch_id, "supplier_id": None},
                                    {"$set": {"supplier_id": s["_id"], "supplier_name": s["supplier_name"]}})
    if r.modified_count != 1:
        raise SupplierError("This delivery was not found, or it already has a supplier.", 409)
    activity.log(db, "supplier.assigned", by=by, branch_id=branch_id, ref=str(delivery_no), now=now_fn(), detail=f"Delivery is from {s['supplier_name']}")
    return s


def overview(db, branch_id: str, now) -> dict:
    rows = [account(db, branch_id, s, now.date()) for s in db["suppliers"].find()]
    rows.sort(key=lambda r: (-money(r["late"]), r["next_due"] or "9999", -money(r["owed"]), r["name"]))
    unknown = [{"no": d["delivery_no"], "date": d["business_date"], "value": d["total_value"], "note": d.get("note")}
               for d in db["deliveries"].find({"branch_id": branch_id, "supplier_id": None, "total_value": {"$gt": 0}}).sort("_id", -1).limit(20)]
    month = now.date().isoformat()[:7]
    paid = sum((money(e["amount"]) for e in db[ENTRIES].find({"branch_id": branch_id, "kind": PAY, "status": ACTIVE, "month": month})), money(0))
    return {"rows": rows, "owed": out(sum((money(r["owed"]) for r in rows), money(0))), "late": out(sum((money(r["late"]) for r in rows), money(0))),
            "paid_this_month": out(paid), "unknown": unknown}
