"""
DAY CLOSE - the cash drawer of each branch, one "day" (shift) at a time.

    Start Day ──► payments, refunds, cash in / cash out ──► Close Day ──► Start Day ...
    (count the opening float)                               (blind count: count the drawer FIRST, then see what was expected)

* Only ONE day can be open per branch. Like the table slot locks, this is enforced by a lock document whose _id is the
  branch id (`day_locks`): a second Start Day fails at the database, even if two people click at once.
* Payments are only accepted while the branch's day is open, and every payment remembers its day. That is what makes
  the cash count possible:

      expected cash = opening float + cash payments + cash tips - cash refunds + cash in - cash out

* Over or short by more than CASH_TOLERANCE_PKR needs a note. A day cannot close while a bill is only partly paid.
* Cash taken OUT of the drawer needs a reason and a manager's approval (app/staff.py; before logins: a name + MANAGER_CODE).
"""
import logging
import secrets

from pymongo.errors import DuplicateKeyError

from chatbot.clock import now_pkt
from . import activity
from . import config
from .common import branch_names, find_branch, iso
from . import staff as staff_service
from .money import PAY_METHODS, ApprovalError, bill_points, clean_reason, money, out
from .numbering import insert_numbered

log = logging.getLogger(__name__)

DAYS, DAY_LOCKS, CASH_MOVES, BILLS = "day_sessions", "day_locks", "cash_moves", "bills"
OPEN, CLOSED = "OPEN", "CLOSED"


class DayError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _branch(db, text) -> dict:
    branch = find_branch(db, text)
    if branch is None:
        raise DayError(f"Unknown branch '{text}'. We have: {branch_names(db)}.", 404)
    return branch


def public(day: dict) -> dict:
    return {k: v for k, v in day.items() if k != "_id"}


# ------------------------------------------------------------------ open / find
def current_day(db, branch_id: str) -> dict | None:
    day = db[DAYS].find_one({"branch_id": branch_id, "status": OPEN})
    return public(day) if day else None


def ready_for_orders(db, branch_id: str) -> bool:
    """May orders be accepted? Not before Start Day (REQUIRE_OPEN_DAY in .env)."""
    return not config.REQUIRE_OPEN_DAY or current_day(db, branch_id) is not None


def require_open_day(db, branch_id: str) -> dict:
    day = current_day(db, branch_id)
    if day is None:
        name = (db["branches"].find_one({"_id": branch_id}) or {}).get("branch_name", branch_id)
        raise DayError(f"The day has not been started at {name}. Start Day first (count the opening cash).", 409)
    return day


def start_day(db, *, branch, opening_float, by: str = "staff", now_fn=now_pkt) -> dict:
    b = _branch(db, branch)
    try:
        float_amount = money(opening_float)
    except ValueError as exc:
        raise DayError(str(exc))
    if not (0 <= float_amount <= 1_000_000):
        raise DayError("The opening cash must be between 0 and 1,000,000.")
    now = now_fn()
    try:
        db[DAY_LOCKS].insert_one({"_id": b["_id"], "at": iso(now)})       # the one-open-day-per-branch lock
    except DuplicateKeyError:
        raise DayError(f"The day is already open at {b['branch_name']}. Close it before starting a new one.", 409)
    doc = {"branch_id": b["_id"], "branch_name": b["branch_name"], "status": OPEN, "business_date": now.date().isoformat(),
           "opening_float": out(float_amount), "opened_at": iso(now), "opened_by": " ".join(str(by).split())[:60] or "staff",
           "created_at": iso(now), "updated_at": iso(now)}
    try:
        insert_numbered(db, DAYS, doc, counter="days", prefix="DAY", year=now.year, number_field="day_no",
                        error_cls=lambda msg: DayError(msg, 503))
    except Exception:
        db[DAY_LOCKS].delete_one({"_id": b["_id"]})
        raise
    db[DAY_LOCKS].update_one({"_id": b["_id"]}, {"$set": {"day_no": doc["day_no"]}})
    log.info("Day %s started at %s with float %s", doc["day_no"], b["branch_name"], doc["opening_float"])
    activity.log(db, "day.started", by=doc["opened_by"], branch_id=b["_id"], ref=doc["day_no"], now=now,
                 detail=f"opening cash PKR {doc['opening_float']:,}")
    from . import orders                                  # here, not at the top: orders uses this module
    orders.send_waiting(db, b["_id"], now_fn)
    return public(doc)


# ------------------------------------------------------------------ cash in / out
def add_cash_move(db, *, branch_id: str, kind: str, amount, reason, by: str = "staff", approved_by=None,
                  manager_code=None, now_fn=now_pkt) -> dict:
    """IN: cash put into the drawer (e.g. more change). OUT: cash taken out (e.g. paying a supplier); needs approval."""
    day = require_open_day(db, branch_id)
    kind = str(kind or "").upper()
    if kind not in ("IN", "OUT"):
        raise DayError("Cash move must be IN or OUT.")
    try:
        value = money(amount)
        why = clean_reason(reason, "cash move")
        approver = None
        if kind == "OUT":
            approver = staff_service.approver_name(db, approved_by, manager_code, "cash_out.approve")
    except ApprovalError as exc:
        raise DayError(str(exc), 403)
    except ValueError as exc:
        raise DayError(str(exc))
    if value <= 0:
        raise DayError("The amount must be more than 0.")
    if kind == "OUT":
        expected = money(day_totals(db, day)["expected_cash"])
        if value > expected:
            raise DayError(f"The drawer should only hold PKR {out(expected):,}; you cannot take out PKR {out(value):,}.", 409)
    now = now_fn()
    doc = {"_id": f"{day['day_no']}:{secrets.token_hex(4)}", "day_no": day["day_no"], "branch_id": branch_id, "kind": kind,
           "amount": out(value), "reason": why, "by": " ".join(str(by).split())[:60] or "staff", "approved_by": approver,
           "at": iso(now)}
    db[CASH_MOVES].insert_one(doc)
    activity.log(db, "day.cash_move", by=doc["by"], branch_id=branch_id, ref=day["day_no"], now=now,
                 detail=f"{kind} PKR {doc['amount']:,}: {why}" + (f" (approved by {approver})" if approver else ""))
    return public(doc)


def cash_moves(db, day_no: str) -> list:
    return [public(m) for m in db[CASH_MOVES].find({"day_no": day_no}).sort("at", 1)]


# ------------------------------------------------------------------ totals
def day_totals(db, day: dict) -> dict:
    """Everything that happened in the drawer during this day, worked out from the bills' payments and refunds."""
    day_no = day["day_no"]
    sales = {m: money(0) for m in PAY_METHODS}
    tips = {m: money(0) for m in PAY_METHODS}
    refunds = {m: money(0) for m in PAY_METHODS}          # refunded bill amounts
    refund_tips = {m: money(0) for m in PAY_METHODS}      # refunded tips (kept apart, like tips)
    bills_paid, discounts, points = 0, money(0), money(0)
    for bill in db[BILLS].find({"$or": [{"payments.day_no": day_no}, {"refunds.day_no": day_no}, {"paid_day_no": day_no}]}):
        for p in bill.get("payments", []):
            if p.get("day_no") == day_no:
                sales[p["method"]] += money(p["amount"])
                tips[p["method"]] += money(p.get("tip", 0))
        for r in bill.get("refunds", []):
            if r.get("day_no") == day_no:
                refunds[r["method"]] += money(r["amount"])
                refund_tips[r["method"]] += money(r.get("tip", 0))
        if bill.get("paid_day_no") == day_no and bill.get("status") == "PAID":
            bills_paid += 1
            discounts += money((bill.get("discount") or {}).get("amount", 0))
            points += bill_points(bill)
    moves = list(db[CASH_MOVES].find({"day_no": day_no}))
    cash_in = sum((money(m["amount"]) for m in moves if m["kind"] == "IN"), money(0))
    cash_out = sum((money(m["amount"]) for m in moves if m["kind"] == "OUT"), money(0))
    expected = (money(day["opening_float"]) + sales["cash"] + tips["cash"] - refunds["cash"] - refund_tips["cash"]
                + cash_in - cash_out)
    net_sales = sum(sales.values(), money(0)) - sum(refunds.values(), money(0))
    voids = db[BILLS].count_documents({"void.day_no": day_no})
    return {"sales_by_method": {m: out(v) for m, v in sales.items()}, "tips_by_method": {m: out(v) for m, v in tips.items()},
            "refunds_by_method": {m: out(v) for m, v in refunds.items()}, "net_sales": out(net_sales),
            "tips": out(sum(tips.values(), money(0)) - sum(refund_tips.values(), money(0))),
            "tips_refunded": out(sum(refund_tips.values(), money(0))), "discounts": out(discounts), "points": out(points),
            "bills_paid": bills_paid,
            "cash_refunds": out(refunds["cash"] + refund_tips["cash"]),                 # everything that left the drawer again
            "bills_voided": voids, "cash_in": out(cash_in), "cash_out": out(cash_out),
            "opening_float": day["opening_float"], "expected_cash": out(expected)}


def open_bills(db, branch_id: str) -> dict:
    found = list(db[BILLS].find({"branch_id": branch_id, "status": {"$in": ["UNPAID", "PARTIALLY_PAID"]}}, {"_id": 1, "status": 1}))
    return {"unpaid": [b["_id"] for b in found if b["status"] == "UNPAID"],
            "partly_paid": [b["_id"] for b in found if b["status"] == "PARTIALLY_PAID"]}


def _rider_cash(db, branch_id: str) -> list:
    """Cash riders have collected but not handed in: it is NOT in the drawer (docs/RIDERS.md)."""
    from . import riders
    return [{"name": r["name"], "cash": r["cash"], "orders": len(r["orders"])} for r in riders.outstanding(db, branch_id) if r["cash"]]


# ------------------------------------------------------------------ close
NOTES_PKR = (5000, 1000, 500, 100, 75, 50, 20, 10, 5, 2, 1)


def count_notes(notes: dict) -> tuple:
    """{"5000": 3, "1000": 12} -> (the clean counts, the total). Kept with the day, so a difference can be looked into later."""
    clean_, total = {}, 0
    for key, many in (notes or {}).items():
        try:
            value, n = int(key), int(many or 0)
        except (TypeError, ValueError):
            raise DayError("Count the notes in whole numbers.")
        if value not in NOTES_PKR or not 0 <= n <= 100_000:
            raise DayError("Count the notes in whole numbers.")
        if n:
            clean_[str(value)] = n
            total += value * n
    return clean_, total


def close_day(db, *, branch_id: str, counted_cash, float_left=None, note=None, notes: dict | None = None, by: str = "staff", now_fn=now_pkt) -> dict:
    """Close with the cash that was COUNTED. The expected amount is worked out here, on the server."""
    day = require_open_day(db, branch_id)
    waiting = open_bills(db, branch_id)
    if waiting["partly_paid"]:
        raise DayError(f"These bills are only partly paid: {', '.join(waiting['partly_paid'])}. "
                       "Take the rest of the payment or void them before closing the day.", 409)
    try:
        counted = money(counted_cash)
        keep = money(float_left) if float_left not in (None, "") else None
    except ValueError as exc:
        raise DayError(str(exc))
    if counted < 0:
        raise DayError("Counted cash cannot be negative.")
    kept_notes, notes_total = count_notes(notes)
    if kept_notes and counted != money(notes_total):
        raise DayError(f"The notes add up to PKR {notes_total:,}, not PKR {out(counted):,}. Count again.")
    if keep is None:
        keep = min(counted, money(day["opening_float"]))            # by default the same float stays for the next day
    if not (0 <= keep <= counted):
        raise DayError("The float left for the next day must be between 0 and the counted cash.")
    totals = day_totals(db, day)
    over_short = counted - money(totals["expected_cash"])
    text = " ".join(str(note or "").split())[:300] or None
    if abs(over_short) > money(config.CASH_TOLERANCE_PKR) and not text:
        word = "over" if over_short > 0 else "short"
        raise DayError(f"The drawer is {word} by PKR {out(abs(over_short)):,}. Add a note explaining it, then close.")
    now = now_fn()
    update = {"status": CLOSED, "closed_at": iso(now), "closed_by": " ".join(str(by).split())[:60] or "staff",
              "counted_cash": out(counted), "expected_cash": totals["expected_cash"], "over_short": out(over_short),
              "float_left": out(keep), "to_bank": out(counted - keep), "note": text, "notes": kept_notes or None, "totals": totals,
              "unpaid_bills_at_close": waiting["unpaid"], "rider_cash_at_close": _rider_cash(db, branch_id), "updated_at": iso(now)}
    result = db[DAYS].update_one({"_id": day["day_no"], "status": OPEN}, {"$set": update})
    if result.modified_count != 1:
        raise DayError("The day was just closed by someone else. Refresh.", 409)
    db[DAY_LOCKS].delete_one({"_id": branch_id})
    log.info("Day %s closed: expected %s, counted %s", day["day_no"], totals["expected_cash"], out(counted))
    activity.log(db, "day.closed", by=update["closed_by"], branch_id=branch_id, ref=day["day_no"], now=now,
                 detail=f"counted {out(counted):,}, expected {totals['expected_cash']:,}, over/short {out(over_short):,}")
    return get_day(db, day["day_no"])


def get_day(db, day_no: str) -> dict:
    day = db[DAYS].find_one({"_id": day_no})
    if day is None:
        raise DayError(f"Day {day_no} was not found.", 404)
    return public(day)


def list_days(db, branch_id: str | None = None, limit: int = 30) -> list:
    query = {"branch_id": branch_id} if branch_id else {}
    return [public(d) for d in db[DAYS].find(query).sort("_id", -1).limit(max(1, min(int(limit), 200)))]
