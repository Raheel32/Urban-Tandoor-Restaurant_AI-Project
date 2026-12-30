"""
SALARIES (docs/SALARIES.md). Permission "payroll.manage": only admins at first, because salaries are private.

    Pay    monthly (a fixed amount) or hourly (from the hours in app/attendance.py), set per person
    Month  base + bonuses - deductions - absent days - advances = what is handed over

* Absent days are a SUGGESTION: one day's pay (the monthly salary / 30) per day marked Absent. The manager types the final
  amount. "On leave" and days nobody marked never cost anything.
* Paying freezes the numbers: a later correction of attendance or pay never changes a slip that was paid.
* An advance is written down when it is given, and comes off the next slip. The profit report counts the salary once.
* The activity log says who was paid for which month, WITHOUT the amount: more people may read that log.

    staff_pay        {_id: username, kind: "monthly" | "hourly", amount}
    pay_entries      {_id, username, month, kind: "advance" | "bonus" | "deduction", amount, note, paid_from, status}
    salary_slips     {_id: "2026-12:username", ..frozen numbers.., status: "PAID" | "CANCELLED"}
"""
import secrets

from pymongo.errors import DuplicateKeyError

from chatbot.clock import now_pkt
from . import activity, attendance, days
from .common import clean, iso
from .expenses import PAID_FROM, month_of
from .money import clean_reason, money, out

PAY, ENTRIES, SLIPS = "staff_pay", "pay_entries", "salary_slips"
KINDS = {"advance": "Advance", "bonus": "Bonus", "deduction": "Deduction"}
DAYS_IN_MONTH, MAX_MONTHLY, MAX_HOURLY = 30, 5_000_000, 50_000
PAID, CANCELLED = "PAID", "CANCELLED"


class PayrollError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _person(db, username) -> dict:
    user = db["staff_users"].find_one({"_id": str(username or "")})
    if user is None:
        raise PayrollError("This person was not found.", 404)
    return user


def _amount(value, most) -> object:
    try:
        n = money(value or 0)
    except ValueError:
        raise PayrollError("Type the amount as a number.")
    if not 0 < n <= most:
        raise PayrollError(f"The amount must be between 1 and {most:,}.")
    return n


def _month(value, now) -> str:
    try:
        return month_of(value, now)
    except Exception as exc:
        raise PayrollError(str(exc))


def set_pay(db, username, *, kind, amount, by: str, now_fn=now_pkt) -> dict:
    user, now = _person(db, username), now_fn()
    if kind not in ("monthly", "hourly"):
        raise PayrollError("Choose monthly or by the hour.")
    value = _amount(amount, MAX_MONTHLY if kind == "monthly" else MAX_HOURLY)
    db[PAY].update_one({"_id": user["_id"]}, {"$set": {"kind": kind, "amount": out(value), "updated_at": iso(now), "updated_by": by}}, upsert=True)
    activity.log(db, "salary.set", by=by, ref=user["_id"], now=now, detail=f"{user['name']}: pay changed ({kind})")
    return db[PAY].find_one({"_id": user["_id"]})


def _slip(db, username: str, month: str) -> dict | None:
    return db[SLIPS].find_one({"_id": f"{month}:{username}", "status": PAID})


def _not_paid(db, username: str, month: str) -> None:
    if _slip(db, username, month):
        raise PayrollError(f"The salary of {month} is already paid. Cancel that payment first, or use the next month.", 409)


def add_entry(db, username, *, month, kind, amount, note=None, paid_from=None, branch_id: str, approved_by=None, by: str, now_fn=now_pkt) -> dict:
    user, now = _person(db, username), now_fn()
    month = _month(month, now)
    if kind not in KINDS:
        raise PayrollError("Choose advance, bonus or deduction.")
    value, why = _amount(amount, MAX_MONTHLY), clean(note, 120)
    if kind == "deduction" and len(why) < 3:
        raise PayrollError("Write why this is deducted. The person has a right to know.")
    if kind == "advance" and paid_from not in PAID_FROM:
        raise PayrollError("Choose how the advance was paid.")
    _not_paid(db, user["_id"], month)
    move = None
    if kind == "advance" and paid_from == "drawer":
        move = days.add_cash_move(db, branch_id=branch_id, kind="OUT", amount=out(value), reason=f"Advance: {user['name']}", approved_by=approved_by,
                                  by=by, now_fn=now_fn)
    doc = {"_id": secrets.token_hex(6), "username": user["_id"], "name": user["name"], "month": month, "kind": kind, "amount": out(value),
           "note": why or None, "paid_from": paid_from if kind == "advance" else None, "branch_id": branch_id, "day_no": (move or {}).get("day_no"),
           "status": "ACTIVE", "by": by, "at": iso(now)}
    db[ENTRIES].insert_one(doc)
    activity.log(db, "salary.entry", by=by, branch_id=branch_id, ref=user["_id"], now=now, detail=f"{user['name']}, {month}: {KINDS[kind].lower()} added")
    return doc


def cancel_entry(db, entry_id, *, by: str, now_fn=now_pkt) -> dict:
    doc, now = db[ENTRIES].find_one({"_id": str(entry_id or ""), "status": "ACTIVE"}), now_fn()
    if doc is None:
        raise PayrollError("This line was already removed.", 404)
    _not_paid(db, doc["username"], doc["month"])
    if doc["paid_from"] == "drawer":
        days.require_open_day(db, doc["branch_id"])
    if db[ENTRIES].update_one({"_id": doc["_id"], "status": "ACTIVE"}, {"$set": {"status": CANCELLED, "cancelled_by": by, "cancelled_at": iso(now)}}).modified_count != 1:
        raise PayrollError("This line was already removed.", 404)
    if doc["paid_from"] == "drawer":
        days.add_cash_move(db, branch_id=doc["branch_id"], kind="IN", amount=doc["amount"], reason=f"Advance taken back: {doc['name']}", by=by, now_fn=now_fn)
    activity.log(db, "salary.entry", by=by, ref=doc["username"], now=now, detail=f"{doc['name']}, {doc['month']}: {KINDS[doc['kind']].lower()} removed")
    return doc


def draft(db, user: dict, month: str, now, marks: list | None = None) -> dict:
    """What this person gets for the month, worked out fresh. marks = their attendance documents of the month (any branch)."""
    if marks is None:
        marks = list(db[attendance.COLLECTION].find({"username": user["_id"], "date": {"$gte": f"{month}-01", "$lte": f"{month}-31"}}))
    pay = db[PAY].find_one({"_id": user["_id"]})
    entries = list(db[ENTRIES].find({"username": user["_id"], "month": month, "status": "ACTIVE"}).sort("at", 1))
    plus = {k: sum((money(e["amount"]) for e in entries if e["kind"] == k), money(0)) for k in KINDS}
    minutes = sum(attendance._minutes(d) for d in marks)                    # finished stays only
    absent = sum(d["status"] == attendance.ABSENT for d in marks)
    base, suggested = money(0), money(0)
    if pay:
        base = money(pay["amount"]) if pay["kind"] == "monthly" else money(money(pay["amount"]) * minutes / 60)
        if pay["kind"] == "monthly":
            suggested = min(base, money(money(pay["amount"]) * absent / DAYS_IN_MONTH))
    return {"username": user["_id"], "name": user["name"], "role": user["role"], "month": month, "pay": pay and {"kind": pay["kind"], "amount": pay["amount"]},
            "minutes": minutes, "worked_days": sum(d["status"] in (attendance.PRESENT, attendance.LATE) for d in marks), "absent": absent,
            "leave": sum(d["status"] == attendance.LEAVE for d in marks), "forgot": sum(attendance._row(d, now)["forgot"] for d in marks),
            "base": out(base), "suggested_absent": out(suggested), **{k: out(v) for k, v in plus.items()},
            "entries": [{"id": e["_id"], **{k: e.get(k) for k in ("kind", "amount", "note", "paid_from", "at", "by")}} for e in entries],
            "gross": out(base + plus["bonus"] - plus["deduction"])}


def pay_out(db, username, *, month, absent_deduction=0, paid_from, branch_id: str, expected, note=None, approved_by=None, by: str, now_fn=now_pkt) -> dict:
    """Pay the month. `expected` = the amount the manager saw: refused when attendance or an advance changed meanwhile."""
    user, now = _person(db, username), now_fn()
    month = _month(month, now)
    d = draft(db, user, month, now)
    if not d["pay"]:
        raise PayrollError("Set this person's pay first.")
    if paid_from not in PAID_FROM:
        raise PayrollError("Choose how it was paid.")
    try:
        off = money(absent_deduction or 0)
        seen = money(expected)
    except ValueError:
        raise PayrollError("Type the amount as a number.")
    earned = money(d["gross"]) - off
    if off < 0 or off > money(d["base"]):
        raise PayrollError("The deduction for absent days cannot be more than the salary.")
    net = earned - money(d["advance"])
    if net < 0:
        raise PayrollError(f"The advances and deductions are PKR {out(-net):,} more than the salary. Move a part of the advance to the next month.", 409)
    if net != seen:
        raise PayrollError(f"Something changed meanwhile: it is now PKR {out(net):,}. Look at it again.", 409)
    slip = {**{k: d[k] for k in ("username", "name", "role", "month", "pay", "minutes", "worked_days", "absent", "leave", "base", "bonus",
                                 "deduction", "advance", "entries")},
            "absent_deduction": out(off), "cost": out(earned), "net": out(net), "paid_from": paid_from, "branch_id": branch_id, "note": clean(note, 120) or None,
            "status": PAID, "by": by, "at": iso(now), "version": secrets.token_hex(4)}
    key = f"{month}:{user['_id']}"
    try:                                                       # the slip first: two people pressing Pay cannot both take cash
        done = db[SLIPS].replace_one({"_id": key, "status": CANCELLED}, slip)
        if done.matched_count != 1:
            db[SLIPS].insert_one({"_id": key, **slip})
    except DuplicateKeyError:
        raise PayrollError("This salary is already paid.", 409)
    if paid_from == "drawer" and net > 0:
        try:
            days.add_cash_move(db, branch_id=branch_id, kind="OUT", amount=out(net), reason=f"Salary {month}: {user['name']}", approved_by=approved_by,
                               by=by, now_fn=now_fn)
        except Exception:
            db[SLIPS].delete_one({"_id": key, "version": slip["version"]})          # no cash was taken: not paid
            raise
    activity.log(db, "salary.paid", by=by, branch_id=branch_id, ref=user["_id"], now=now, detail=f"{user['name']}: {month}, {PAID_FROM[paid_from].lower()}")
    return {"_id": key, **slip}


def cancel_slip(db, username, month, *, reason, by: str, now_fn=now_pkt) -> dict:
    slip, now = _slip(db, str(username or ""), str(month or "")), now_fn()
    if slip is None:
        raise PayrollError("There is no paid salary to cancel.", 404)
    why, drawer = clean_reason(reason, "cancellation"), slip["paid_from"] == "drawer" and slip["net"]
    if drawer:
        days.require_open_day(db, slip["branch_id"])
    r = db[SLIPS].update_one({"_id": slip["_id"], "status": PAID, "version": slip["version"]},
                             {"$set": {"status": CANCELLED, "cancelled": {"reason": why, "by": by, "at": iso(now)}}})
    if r.modified_count != 1:
        raise PayrollError("This payment was just changed. Refresh.", 409)
    if drawer:
        days.add_cash_move(db, branch_id=slip["branch_id"], kind="IN", amount=slip["net"], reason=f"Salary cancelled: {slip['name']}", by=by, now_fn=now_fn)
    activity.log(db, "salary.cancelled", by=by, branch_id=slip["branch_id"], ref=slip["username"], now=now, detail=f"{slip['name']}: {month} ({why})")
    return slip


def overview(db, branch_id: str, month, now) -> dict:
    month = _month(month, now)
    slips = {s["username"]: s for s in db[SLIPS].find({"month": month, "status": PAID})}
    marks: dict = {}
    for d in db[attendance.COLLECTION].find({"date": {"$gte": f"{month}-01", "$lte": f"{month}-31"}}):
        marks.setdefault(d["username"], []).append(d)
    people = {u["_id"]: u for u in attendance._people(db, branch_id)}
    for name, s in slips.items():                               # somebody who left, but was paid here for this month
        if s["branch_id"] == branch_id and name not in people:
            people[name] = {"_id": name, "name": s["name"], "role": s["role"]}
    rows = []
    for u in people.values():
        s = slips.get(u["_id"])
        rows.append({**draft(db, u, month, now, marks.get(u["_id"], [])), "slip": s and {k: s.get(k) for k in (
            "minutes", "worked_days", "absent", "leave", "base", "bonus", "deduction", "absent_deduction", "advance", "net", "cost", "paid_from", "at", "by",
            "note", "entries", "pay")}})
    return {"month": month, "ended": month < now.date().isoformat()[:7], "rows": rows,
            "paid": out(sum((money(r["slip"]["net"]) for r in rows if r["slip"]), money(0))), "waiting": sum(bool(r["pay"]) and not r["slip"] for r in rows)}


def cost(db, branch_id: str | None, month: str) -> dict:
    """For the profit report: what the paid salaries of this month cost (advances are part of the salary, not extra)."""
    slips = list(db[SLIPS].find({"month": month, "status": PAID, **({"branch_id": branch_id} if branch_id else {})}))
    paid = {s["username"] for s in db[SLIPS].find({"month": month, "status": PAID}, {"username": 1})}
    here = attendance._people(db, branch_id) if branch_id else list(db["staff_users"].find({"active": True}))
    with_pay = {p["_id"] for p in db[PAY].find({}, {"_id": 1})}
    return {"total": out(sum((money(s["cost"]) for s in slips), money(0))), "people": len(slips),
            "not_paid": sorted(u["name"] for u in here if u["_id"] in with_pay and u["_id"] not in paid),
            "no_pay": sorted(u["name"] for u in here if u["_id"] not in with_pay and u["_id"] not in paid)}
