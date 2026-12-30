"""
EXPENSES: rent, electricity, gas, repairs (docs/EXPENSES.md). Permission "expenses.manage".

* Ingredients do NOT belong here: they come in through Stock > Purchasing, and the profit report counts them when a dish is
  cooked. Salaries belong in Admin > Salaries. Writing them here too would count them twice.
* Paid from the drawer = a "cash out" of today's day close is made by itself (with the same approval), so the count still fits.
* Nothing is deleted. A mistake is cancelled with a reason; drawer money then goes back in as "cash in".
* `monthly` = comes every month: next month the screen reminds you of it.

    expenses   {_id: "EXP-2026-000001", branch_id, date, category, amount, paid_from, payee, note, monthly, status, ...}
"""
from datetime import date as Date, timedelta

from chatbot.clock import now_pkt
from . import activity, days
from .common import clean, iso
from .money import clean_reason, money, out
from .numbering import insert_numbered

EXPENSES = "expenses"
CATEGORIES = ("Rent", "Electricity", "Gas", "Water", "Internet and phone", "Repairs", "Cleaning", "Packing material", "Transport and fuel",
              "Marketing", "Foodpanda commission", "Taxes and fees", "Equipment", "Other")
PAID_FROM = {"drawer": "Cash drawer", "bank": "Bank", "owner": "Owner paid"}
ACTIVE, CANCELLED, MAX_AMOUNT, BACK_DAYS = "ACTIVE", "CANCELLED", 20_000_000, 400


class ExpenseError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def month_of(value, now) -> str:
    text = str(value or now.date().isoformat()[:7])
    try:
        Date.fromisoformat(f"{text}-01")
    except ValueError:
        raise ExpenseError("The month must look like 2026-12.")
    if text > now.date().isoformat()[:7]:
        raise ExpenseError("This month has not come yet.")
    return text


def month_before(month: str) -> str:
    return (Date.fromisoformat(f"{month}-01") - timedelta(days=1)).isoformat()[:7]


def add(db, *, branch_id: str, category, amount, date=None, paid_from="bank", payee=None, note=None, monthly=False, client_key=None,
        approved_by=None, by: str, now_fn=now_pkt) -> dict:
    now = now_fn()
    if client_key:                                                 # the button was pressed twice: the same expense again
        client_key = f"{branch_id}:{clean(client_key, 60)}"
        old = db[EXPENSES].find_one({"client_key": client_key})
        if old:
            return old
    if category not in CATEGORIES:
        raise ExpenseError("Choose what the money was for.")
    if paid_from not in PAID_FROM:
        raise ExpenseError("Choose how it was paid.")
    try:
        value = money(amount or 0)
        day = Date.fromisoformat(str(date)) if date else now.date()
    except ValueError:
        raise ExpenseError("Check the amount and the date.")
    if not 0 < value <= MAX_AMOUNT:
        raise ExpenseError(f"The amount must be between 1 and {MAX_AMOUNT:,}.")
    if day > now.date() or day < now.date() - timedelta(days=BACK_DAYS):
        raise ExpenseError("The date must be today or before (at most about a year ago).")
    if paid_from == "drawer" and day != now.date():
        raise ExpenseError("Money from the drawer can only be written down on the same day: the drawer of an older day is already counted. "
                           "Choose Bank or Owner paid, or use today.")
    who, move = clean(payee, 60) or None, None
    if paid_from == "drawer":
        move = days.add_cash_move(db, branch_id=branch_id, kind="OUT", amount=out(value), reason=f"{category}{f', {who}' if who else ''}",
                                  approved_by=approved_by, by=by, now_fn=now_fn)
    doc = {"branch_id": branch_id, "date": day.isoformat(), "month": day.isoformat()[:7], "category": category, "amount": out(value),
           "paid_from": paid_from, "payee": who, "note": clean(note, 200) or None, "monthly": bool(monthly), "status": ACTIVE,
           "day_no": (move or {}).get("day_no"), "by": by, "created_at": iso(now)}
    if client_key:
        doc["client_key"] = client_key
    insert_numbered(db, EXPENSES, doc, counter="expenses", prefix="EXP", year=now.year, number_field="expense_no",
                    error_cls=lambda m: ExpenseError(m, 503))
    activity.log(db, "expense.added", by=by, branch_id=branch_id, ref=doc["_id"], now=now,
                 detail=f"{category} PKR {doc['amount']:,}, {PAID_FROM[paid_from].lower()}")
    return doc


def cancel(db, expense_no: str, *, branch_id: str, reason, by: str, now_fn=now_pkt) -> dict:
    doc, now = db[EXPENSES].find_one({"_id": str(expense_no or ""), "branch_id": branch_id}), now_fn()
    if doc is None:
        raise ExpenseError("This expense was not found.", 404)
    why = clean_reason(reason, "cancellation")
    if doc["paid_from"] == "drawer":
        days.require_open_day(db, branch_id)                         # the money goes back into a drawer that is being counted
    r = db[EXPENSES].update_one({"_id": doc["_id"], "status": ACTIVE},
                                {"$set": {"status": CANCELLED, "cancelled": {"reason": why, "by": by, "at": iso(now)}}})
    if r.modified_count != 1:
        raise ExpenseError("This expense is already cancelled.", 409)
    if doc["paid_from"] == "drawer":
        days.add_cash_move(db, branch_id=branch_id, kind="IN", amount=doc["amount"], reason=f"{doc['_id']} cancelled: {why}", by=by, now_fn=now_fn)
    activity.log(db, "expense.cancelled", by=by, branch_id=branch_id, ref=doc["_id"], now=now, detail=f"{doc['category']} PKR {doc['amount']:,}: {why}")
    return db[EXPENSES].find_one({"_id": doc["_id"]})


def total(db, branch_id: str | None, month: str) -> dict:
    """{category: PKR} of a month, without the cancelled ones."""
    per: dict = {}
    for e in db[EXPENSES].find({"month": month, "status": ACTIVE, **({"branch_id": branch_id} if branch_id else {})}):
        per[e["category"]] = per.get(e["category"], money(0)) + money(e["amount"])
    return {k: out(v) for k, v in sorted(per.items(), key=lambda x: -x[1])}


def overview(db, branch_id: str, month, now) -> dict:
    month = month_of(month, now)
    rows = list(db[EXPENSES].find({"branch_id": branch_id, "month": month}).sort([("date", -1), ("_id", -1)]))
    per = total(db, branch_id, month)
    here = {(e["category"], e.get("payee")) for e in rows if e["status"] == ACTIVE}
    waiting = {(e["category"], e.get("payee")): e for e in db[EXPENSES].find(
        {"branch_id": branch_id, "month": month_before(month), "monthly": True, "status": ACTIVE}).sort("_id", 1)}
    keep = ("expense_no", "date", "category", "amount", "paid_from", "payee", "note", "monthly", "status", "by", "cancelled")
    return {"month": month, "rows": [{k: e.get(k) for k in keep} for e in rows], "by_category": [{"category": k, "amount": v} for k, v in per.items()],
            "total": out(sum((money(v) for v in per.values()), money(0))),
            "not_yet": [{k: e.get(k) for k in ("category", "payee", "amount", "paid_from")} for key, e in waiting.items() if key not in here]}
