"""
BILLS - turning orders into money, in ONE place (shared by the API and the staff app).

    order(s) / seated table ──► create_bill ──► UNPAID ──payment──► PARTIALLY_PAID ──payment──► PAID
                                    │              │  discount (before the first payment; reason + approval)
                                    │              └──void (reason + approval) ──► VOID   (payments are refunded)
                                    └── an order can be on only ONE bill that is not void

  bill total = subtotal - discount + tax (only if TAX_PERCENT is set) + delivery fee
  a payment  = amount towards the bill + optional tip (tips are kept apart from sales) ; cash also records received and change
  split      = several payments on one bill, each with its own method; split_equal() gives amounts that add up exactly

Every payment and refund is stamped with the branch's open day (app/days.py), which is how Day Close knows what should be
in the drawer. All money is Decimal (app/money.py). Every change is conditional on the bill's `version`, so two cashiers
can never record the same payment twice.
"""
import logging
import secrets

from chatbot.clock import now_pkt
from . import activity
from . import config
from .common import clean, iso
from . import days as day_service
from . import staff as staff_service
from . import rooms
from . import table_access
from .money import ApprovalError, bill_points, clean_reason, money, out, split_equal
from .numbering import insert_numbered

log = logging.getLogger(__name__)

BILLS, ORDERS, RESERVATIONS = "bills", "orders", "reservations"
UNPAID, PARTIALLY_PAID, PAID, VOID = "UNPAID", "PARTIALLY_PAID", "PAID", "VOID"
OPEN_BILL_STATUSES = (UNPAID, PARTIALLY_PAID)
METHODS = {"cash": "Cash", "card": "Card", "online": "Online transfer", "foodpanda": "Foodpanda", "gift": "Gift card"}     # app/foodpanda.py, app/giftcards.py
NOT_BILLABLE = ("REJECTED", "CANCELLED")


class BillError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ amounts
def amounts(bill: dict) -> dict:
    """Recalculate every amount of a bill from its parts (never trust a stored total)."""
    subtotal = money(bill["subtotal"])
    discount = money((bill.get("discount") or {}).get("amount", 0))
    # loyalty points (app/loyalty.py): used by the customers at checkout + by staff on this bill. 1 point = PKR 1
    points = bill_points(bill)
    taxable = subtotal - discount - points
    rate = bill.get("tax_percent")
    tax = money(taxable * money(rate) / 100) if rate is not None else money(0)
    fee = money(bill.get("delivery_fee") or 0)
    # extra charges (app/charges.py): a percent is worked out here, so it follows the discount
    charges = [{**c, "amount": out(money(taxable * money(c["value"]) / 100) if c["kind"] == "percent" else money(c["value"]))}
               for c in bill.get("charges") or []]
    total = taxable + tax + fee + sum((money(c["amount"]) for c in charges), money(0))
    paid = sum((money(p["amount"]) for p in bill.get("payments", [])), money(0)) \
        - sum((money(r["amount"]) for r in bill.get("refunds", [])), money(0))
    tips = sum((money(p.get("tip", 0)) for p in bill.get("payments", [])), money(0))
    return {"subtotal": subtotal, "discount": discount, "points": points, "tax": tax, "delivery_fee": fee, "charges": charges, "total": total,
            "paid": paid, "tips": tips, "balance": total - paid}


def _with_amounts(bill: dict) -> dict:
    a = amounts(bill)
    view = {k: v for k, v in bill.items() if k != "_id"}
    view.update({"charges": a["charges"], "points": out(a["points"]), "subtotal": out(a["subtotal"]), "tax": out(a["tax"]), "total": out(a["total"]), "paid": out(a["paid"]),
                 "tips": out(a["tips"]), "balance": out(a["balance"])})
    return view


# ------------------------------------------------------------------ creating a bill
def unbilled_orders(db, branch_id: str, limit: int = 50) -> list:
    """Orders that can still be billed: not rejected or cancelled, not on a bill yet (newest first)."""
    query = {"branch_id": branch_id, "status": {"$nin": list(NOT_BILLABLE)}, "bill_no": {"$exists": False}}
    return [{k: v for k, v in o.items() if k not in ("_id", "session_id", "client_key")}
            for o in db[ORDERS].find(query).sort("_id", -1).limit(limit)]


def create_bill(db, *, order_nos=None, reservation_no=None, by: str = "staff", now_fn=now_pkt) -> dict:
    """One bill for the given orders, or for every unbilled order of a seated table (reservation_no)."""
    table_nos, guest = None, None
    if reservation_no:
        res = db[RESERVATIONS].find_one({"_id": reservation_no})
        if res is None:
            raise BillError(f"Reservation {reservation_no} was not found.", 404)
        order_nos = [n for n in res.get("order_nos", [])
                     if (o := db[ORDERS].find_one({"_id": n})) and o["status"] not in NOT_BILLABLE and not o.get("bill_no")]
        if not order_nos:
            raise BillError(f"{reservation_no} has no orders left to bill.", 409)
        table_nos, guest = res.get("table_nos"), res["guest"]["name"]
    order_nos = list(dict.fromkeys(str(n).strip().upper() for n in (order_nos or []) if str(n).strip()))
    if not order_nos:
        raise BillError("Choose at least one order to bill.")
    orders = [db[ORDERS].find_one({"_id": n}) for n in order_nos]
    missing = [n for n, o in zip(order_nos, orders) if o is None]
    if missing:
        raise BillError(f"Order {', '.join(missing)} was not found.", 404)
    if len(orders) > 1 and any(o.get("partner") for o in orders):
        raise BillError("A Foodpanda order gets its own bill.")
    if len({o["branch_id"] for o in orders}) > 1:
        raise BillError("All orders on one bill must be from the same branch.")
    for o in orders:
        if o["status"] in NOT_BILLABLE:
            raise BillError(f"Order {o['order_no']} is {o['status'].lower()}, so it cannot be billed.", 409)
        if o.get("bill_no"):
            raise BillError(f"Order {o['order_no']} is already on bill {o['bill_no']}.", 409)

    # claim the orders first (conditional: only if nobody else billed them meanwhile), then number the bill
    hold = secrets.token_hex(8)
    claimed = []
    for o in orders:
        r = db[ORDERS].update_one({"_id": o["_id"], "bill_no": {"$exists": False}, "bill_hold": {"$exists": False}},
                                  {"$set": {"bill_hold": hold}})
        if r.modified_count != 1:
            db[ORDERS].update_many({"bill_hold": hold}, {"$unset": {"bill_hold": ""}})
            raise BillError(f"Order {o['order_no']} was just billed by someone else. Refresh.", 409)
        claimed.append(o["_id"])

    now = now_fn()
    fees = [o.get("delivery_fee_pkr") for o in orders if o["order_type"] == "delivery"]
    lines = [{**ln, "order_no": o["order_no"]} for o in orders for ln in o["lines"]]
    visit = reservation_no or orders[0].get("reservation_no") or orders[0].get("table_visit")
    doc = {"branch_id": orders[0]["branch_id"], "branch_name": orders[0]["branch_name"], "order_nos": order_nos,
           "reservation_no": reservation_no or orders[0].get("reservation_no"),
           "order_types": sorted({o["order_type"] for o in orders}),
           "table_nos": table_nos or sorted({o["table_no"] for o in orders if o.get("table_no")}) or None,
           "customer": guest or orders[0]["customer"]["name"], "lines": lines,
           "subtotal": out(sum((money(o["subtotal_pkr"]) for o in orders), money(0))),
           "delivery_fee": out(sum((money(f) for f in fees if f is not None), money(0))),
           "delivery_fee_note": ("Delivery charge not set up: agree it with the customer." if any(f is None for f in fees) else None),
           "tax_percent": config.TAX_PERCENT, "tax_label": config.TAX_LABEL if config.TAX_PERCENT is not None else None,
           "discount": _promo_discount(orders, iso(now)), "charges": rooms.bill_lines(db, orders, visit, iso(now)), "visit": visit, "channel": (orders[0].get("partner") or {}).get("id"), "points_orders": sum(int((o.get("points") or {}).get("used") or 0) for o in orders),
           "points_staff": None, "payments": [], "refunds": [], "status": UNPAID, "version": 1,
           "status_history": [{"status": UNPAID, "at": iso(now), "by": clean(by) or "staff"}],
           "business_date": now.date().isoformat(), "created_by": clean(by) or "staff",
           "created_at": iso(now), "updated_at": iso(now)}
    try:
        insert_numbered(db, BILLS, doc, counter="bills", prefix="BILL", year=now.year, number_field="bill_no",
                        error_cls=lambda msg: BillError(msg, 503))
    except Exception:
        db[ORDERS].update_many({"bill_hold": hold}, {"$unset": {"bill_hold": ""}})
        raise
    db[ORDERS].update_many({"bill_hold": hold}, {"$set": {"bill_no": doc["bill_no"]}, "$unset": {"bill_hold": ""}})
    log.info("Bill %s for %s", doc["bill_no"], ", ".join(order_nos))
    result = _with_amounts(doc)
    activity.log(db, "bill.created", by=doc["created_by"], branch_id=doc["branch_id"], ref=doc["bill_no"], now=now,
                 detail=f"{', '.join(order_nos)}: PKR {result['total']:,}")
    _settle_points(db, result, by, now_fn)
    return result


def _promo_discount(orders: list, at: str) -> dict | None:
    """The promo codes the customers used at checkout (app/promos.py) become the bill's discount."""
    used = [o["promo"] for o in orders if o.get("promo")]
    if not used:
        return None
    amount = out(sum((money(p["amount"]) for p in used), money(0)))
    return {"type": "amount", "value": amount, "amount": amount, "reason": f"Code {', '.join(sorted({p['code'] for p in used}))}",
            "approved_by": "promo code", "approved_by_user": None, "by": "customer", "at": at}


def _free_code(db, bill: dict) -> None:
    """A code that staff typed on this bill can be used again: the discount was taken off or replaced, or the bill is void."""
    from . import promos
    promos.give_back(db, (bill.get("discount") or {}).get("promo_use"))


def _settle_points(db, bill: dict, by, now_fn) -> None:
    """What the bill's completed orders earn follows what is really paid (app/loyalty.py)."""
    from . import loyalty                                # here, not at the top: loyalty uses orders and bills
    loyalty.settle_quietly(db, bill["order_nos"], by=clean(by) or "staff", now_fn=now_fn)


def set_staff_points(db, bill_no: str, points: dict | None, *, by: str = "staff", now_fn=now_pkt) -> dict:
    """Called by app/loyalty.py, which has already taken the points: {"phone", "points"} on the bill, or None (off again).
    Only before the first payment, and once per bill."""
    bill = _load(db, bill_no)
    if bill["status"] != UNPAID or bill.get("payments"):
        raise BillError("Points can only be used before the first payment.", 409)
    if points and bill.get("points_staff"):
        raise BillError("Points were already used on this bill. Remove them first.", 409)
    now, old = now_fn(), bill.get("points_staff") or {}
    what = f"{points['points']} points used" if points else f"{old.get('points', 0)} points taken off again"
    saved = _save(db, bill, {"points_staff": {**points, "by": clean(by) or "staff", "at": iso(now)} if points else None},
                  {"status": UNPAID, "at": iso(now), "by": clean(by), "note": what}, now)
    activity.log(db, "bill.points", by=by, branch_id=bill["branch_id"], ref=bill["_id"], detail=what, now=now)
    return _with_amounts(saved)


# ------------------------------------------------------------------ reading
def _load(db, bill_no: str) -> dict:
    bill = db[BILLS].find_one({"_id": str(bill_no).strip().upper()})
    if bill is None:
        raise BillError(f"Bill {bill_no} was not found.", 404)
    return bill


def get_bill(db, bill_no: str) -> dict:
    return _with_amounts(_load(db, bill_no))


def list_bills(db, *, branch_id=None, statuses=None, business_date=None, limit: int = 100) -> list:
    query: dict = {}
    if branch_id:
        query["branch_id"] = branch_id
    if statuses:
        query["status"] = {"$in": list(statuses)}
    if business_date:
        query["business_date"] = business_date
    return [_with_amounts(b) for b in db[BILLS].find(query).sort("_id", -1).limit(max(1, min(int(limit), 500)))]


def split(db, bill_no: str, parts: int) -> list:
    """What each of `parts` people pays so the remaining balance is covered exactly."""
    bill = _load(db, bill_no)
    if not 1 <= int(parts) <= 30:
        raise BillError("Split into 1 to 30 parts.")
    return [out(x) for x in split_equal(amounts(bill)["balance"], int(parts))]


# ------------------------------------------------------------------ changing a bill (always conditional on the version)
def _save(db, bill: dict, changes: dict, entry: dict | None, now) -> dict:
    update = {"$set": {**changes, "updated_at": iso(now)}, "$inc": {"version": 1}}
    if entry:
        update["$push"] = {"status_history": entry}
    result = db[BILLS].update_one({"_id": bill["_id"], "version": bill["version"]}, update)
    if result.modified_count != 1:
        raise BillError(f"Bill {bill['_id']} was just changed by someone else. Refresh and try again.", 409)
    return _load(db, bill["_id"])


def apply_discount(db, bill_no: str, *, kind: str, value=None, reason=None, approved_by=None, manager_code=None,
                   by: str = "staff", now_fn=now_pkt) -> dict:
    """kind: 'percent' | 'amount' | 'none' (removes it). Only before the first payment."""
    bill = _load(db, bill_no)
    if bill["status"] != UNPAID or bill.get("payments"):
        raise BillError("A discount can only be changed before the first payment.", 409)
    kind = str(kind or "").lower()
    now = now_fn()
    if kind == "none":
        saved = _save(db, bill, {"discount": None}, {"status": UNPAID, "at": iso(now), "by": clean(by),
                                                     "note": "discount removed"}, now)
        _free_code(db, bill)
        activity.log(db, "bill.discount", by=by, branch_id=bill["branch_id"], ref=bill["_id"], detail="removed", now=now)
        _settle_points(db, saved, by, now_fn)
        return _with_amounts(saved)
    if kind not in ("percent", "amount"):
        raise BillError("Discount type must be percent, amount or none.")
    try:
        v = money(value)
        why = clean_reason(reason, "discount")
        approver = staff_service.approver_name(db, approved_by, manager_code, "discounts.approve")
    except ApprovalError as exc:
        raise BillError(str(exc), 403)
    except ValueError as exc:
        raise BillError(str(exc))
    subtotal = money(bill["subtotal"])
    if v <= 0:
        raise BillError("The discount must be more than 0.")
    if kind == "percent":
        if v > money(config.MAX_DISCOUNT_PERCENT):
            raise BillError(f"Discounts above {config.MAX_DISCOUNT_PERCENT:g}% are not allowed.")
        amount = money(subtotal * v / 100)
    else:
        if v > subtotal * money(config.MAX_DISCOUNT_PERCENT) / 100:
            raise BillError(f"Discounts above {config.MAX_DISCOUNT_PERCENT:g}% of the food total are not allowed.")
        amount = v
    points = amounts(bill)["points"]
    if points and amount >= subtotal - points:
        raise BillError(f"PKR {out(points):,} of this bill is already paid with points: the discount must be smaller.")
    discount = {"type": kind, "value": out(v), "amount": out(amount), "reason": why, "approved_by": approver,
                "approved_by_user": getattr(approved_by, "username", None), "by": clean(by) or "staff", "at": iso(now)}
    saved = _save(db, bill, {"discount": discount},
                  {"status": UNPAID, "at": iso(now), "by": clean(by), "note": f"discount {out(amount)} ({why}), approved by {approver}"},
                  now)
    _free_code(db, bill)
    activity.log(db, "bill.discount", by=by, branch_id=bill["branch_id"], ref=bill["_id"], now=now,
                 detail=f"PKR {out(amount):,} ({why}), approved by {approver}")
    _settle_points(db, saved, by, now_fn)
    return _with_amounts(saved)


def apply_credit_discount(db, bill_no: str, *, amount, reason: str, approved_by: str, by: str = "staff",
                          promo_use: str | None = None, now_fn=now_pkt) -> dict:
    """A complaint credit (app/complaints.py) becomes this bill's discount. It was approved by a manager when the complaint
    was resolved, so no new approval is asked. At most the food total; only before the first payment."""
    bill = _load(db, bill_no)
    if bill["status"] != UNPAID or bill.get("payments"):
        raise BillError("A discount can only be changed before the first payment.", 409)
    if bill.get("discount"):
        raise BillError("This bill already has a discount. Remove it first to use the complaint credit.", 409)
    now = now_fn()
    value = min(money(amount), money(bill["subtotal"]) - amounts(bill)["points"])
    why = clean(reason, 120)
    discount = {"type": "amount", "value": out(value), "amount": out(value), "reason": why, "approved_by": clean(approved_by),
                "approved_by_user": None, "by": clean(by) or "staff", "at": iso(now), **({"promo_use": promo_use} if promo_use else {"credit": True})}
    saved = _save(db, bill, {"discount": discount},
                  {"status": UNPAID, "at": iso(now), "by": clean(by), "note": f"discount {out(value)} ({why})"}, now)
    activity.log(db, "bill.discount", by=by, branch_id=bill["branch_id"], ref=bill["_id"], now=now,
                 detail=f"PKR {out(value):,} ({why}), approved by {clean(approved_by)}")
    _settle_points(db, saved, by, now_fn)
    return _with_amounts(saved)


def record_payment(db, bill_no: str, *, method: str, amount=None, tip=0, received=None, reference=None,
                   gift_card: str | None = None, by: str = "staff", now_fn=now_pkt) -> dict:
    """Take a payment towards the bill. amount = the bill part (default: everything left); tip is extra.
    Cash: `received` is what the customer handed over; the change is worked out."""
    bill = _load(db, bill_no)
    if bill["status"] not in OPEN_BILL_STATUSES:
        raise BillError(f"Bill {bill['_id']} is {bill['status'].lower()}; no more payments can be taken.", 409)
    method = str(method or "").lower()
    if method not in METHODS:
        raise BillError(f"Payment method must be one of: {', '.join(METHODS)}.")
    if (method == "foodpanda") != (bill.get("channel") == "foodpanda"):    # else cash could be put in a pocket as "Foodpanda"
        raise BillError("Foodpanda pays this order later: it cannot be paid here another way." if bill.get("channel") == "foodpanda"
                        else "Only an order entered as a Foodpanda order can be paid by Foodpanda.")
    if (method == "gift") != bool(gift_card):                 # only app/giftcards.py pays this way: it takes the money off the card
        raise BillError("Type the code of the gift card (dashboard > the bill > Pay with a gift card).")
    day = day_service.require_open_day(db, bill["branch_id"])
    a = amounts(bill)
    try:
        pay = a["balance"] if amount in (None, "") else money(amount)
        tip_amount = money(tip or 0)
        given = money(received) if received not in (None, "") else None
    except ValueError as exc:
        raise BillError(str(exc))
    if pay <= 0:
        raise BillError("The payment must be more than 0.")
    if pay > a["balance"]:
        raise BillError(f"Only PKR {out(a['balance']):,} is left to pay on this bill. Put anything extra as a tip.")
    if tip_amount < 0:
        raise BillError("The tip cannot be negative.")
    change = money(0)
    if method == "cash":
        given = pay + tip_amount if given is None else given
        if given < pay + tip_amount:
            raise BillError(f"Cash received (PKR {out(given):,}) is less than the payment plus tip (PKR {out(pay + tip_amount):,}).")
        change = given - pay - tip_amount
    else:
        given = None
    now = now_fn()
    n = len(bill.get("payments", [])) + 1
    payment = {"payment_id": f"{bill['_id']}-P{n}", "method": method, "amount": out(pay), "tip": out(tip_amount),
               "received": out(given) if given is not None else None, "change": out(change),
               "reference": clean(reference, 80) or None, "day_no": day["day_no"], "by": clean(by) or "staff", "at": iso(now), **({"gift_card": gift_card} if gift_card else {})}
    new_balance = a["balance"] - pay
    status = PAID if new_balance == 0 else PARTIALLY_PAID
    changes = {"payments": bill.get("payments", []) + [payment], "status": status}
    if status == PAID:
        changes.update(paid_at=iso(now), paid_day_no=day["day_no"])
    saved = _save(db, bill, changes, {"status": status, "at": iso(now), "by": clean(by),
                                      "note": f"{METHODS[method]} {out(pay)}" + (f" + tip {out(tip_amount)}" if tip_amount else "")},
                  now)
    if status == PAID:
        methods = sorted({p["method"] for p in saved["payments"]})
        db[ORDERS].update_many({"_id": {"$in": saved["order_nos"]}},
                               {"$set": {"payment.status": "paid", "payment.bill_no": saved["_id"],
                                         "payment.paid_with": ", ".join(METHODS[m] for m in methods)}})
    activity.log(db, "bill.payment", by=by, branch_id=bill["branch_id"], ref=bill["_id"], now=now,
                 detail=f"{METHODS[method]} PKR {out(pay):,}" + (f" + tip {out(tip_amount):,}" if tip_amount else "")
                        + (" (paid in full)" if status == PAID else f" ({out(new_balance):,} left)"))
    if status == PAID:
        table_access.after_payment(db, saved, by=clean(by) or "staff", now_fn=now_fn)
    return _with_amounts(saved)


def void_bill(db, bill_no: str, *, reason, approved_by=None, manager_code=None, by: str = "staff", now_fn=now_pkt) -> dict:
    """Cancel a bill. Its orders can be billed again. Any money taken is refunded (needs the branch's day to be open)."""
    bill = _load(db, bill_no)
    if bill["status"] == VOID:
        raise BillError(f"Bill {bill['_id']} is already void.", 409)
    try:
        why = clean_reason(reason, "void")
        approver = staff_service.approver_name(db, approved_by, manager_code, "voids.approve")
    except ApprovalError as exc:
        raise BillError(str(exc), 403)
    except ValueError as exc:
        raise BillError(str(exc))
    now = now_fn()
    refunded = {p["payment_id"] for p in bill.get("refunds", [])}
    to_refund = [p for p in bill.get("payments", []) if p["payment_id"] not in refunded]
    day = day_service.require_open_day(db, bill["branch_id"]) if to_refund else day_service.current_day(db, bill["branch_id"])
    refunds = bill.get("refunds", []) + [
        {"payment_id": p["payment_id"], "method": p["method"], "amount": p["amount"], "tip": p.get("tip", 0),
         "day_no": day["day_no"], "by": clean(by) or "staff", "at": iso(now)} for p in to_refund]
    void = {"reason": why, "approved_by": approver, "approved_by_user": getattr(approved_by, "username", None),
            "by": clean(by) or "staff", "at": iso(now), "day_no": day["day_no"] if day else None}
    saved = _save(db, bill, {"status": VOID, "void": void, "refunds": refunds},
                  {"status": VOID, "at": iso(now), "by": clean(by), "note": f"{why} (approved by {approver})"}, now)
    _free_code(db, bill)
    for p in to_refund:
        if p.get("gift_card"):                            # the amount goes back on the card, not to the guest in cash
            from . import giftcards
            giftcards.give_back(db, p["gift_card"], p["amount"], bill_no=saved["_id"], by=clean(by) or "staff", now_fn=now_fn)
    db[ORDERS].update_many({"bill_no": saved["_id"]}, {"$unset": {"bill_no": "", "payment.bill_no": "", "payment.paid_with": ""},
                                                       "$set": {"payment.status": "unpaid"}})
    staff_points = saved.get("points_staff")
    if staff_points:                                     # points a customer used at checkout stay on their order instead
        from . import loyalty
        loyalty.give_back(db, staff_points["phone"], staff_points["points"], now=now, by=clean(by) or "staff",
                          bill_no=saved["_id"])
    _settle_points(db, saved, by, now_fn)
    refunded_total = sum((money(r["amount"]) + money(r.get("tip", 0)) for r in refunds[len(bill.get("refunds", [])):]), money(0))
    activity.log(db, "bill.void", by=by, branch_id=bill["branch_id"], ref=bill["_id"], now=now,
                 detail=f"{why}, approved by {approver}" + (f"; refunded PKR {out(refunded_total):,}" if refunded_total else ""))
    return _with_amounts(saved)


# ------------------------------------------------------------------ receipt
def receipt_text(bill: dict, for_customer: bool = False, width: int = 40, header: list | None = None,
                 footer: str | None = None) -> str:
    """A plain-text receipt (shown on screen, downloadable, printed: app/tickets.py). for_customer=True leaves out what is
    only for staff (the discount's reason, the "tax not configured" note). width = characters per line (32 on 58 mm paper)."""
    a = {k: money(bill[k]) for k in ("subtotal", "tax", "total", "paid", "tips", "balance")}
    w = max(28, int(width))
    top = header or ["URBAN TANDOOR & GRILL", bill["branch_name"]]       # the branch's print settings can change it
    rows = [part.center(w) for line in top if line for part in _cut_lines(str(line), w)] + ["-" * w,
            f"Bill: {bill['bill_no']}", f"Date: {bill['created_at'][:16].replace('T', ' ')}",
            f"Customer: {bill['customer']}"]
    if bill.get("table_nos"):
        rows.append("Table: " + ", ".join(str(n) for n in bill["table_nos"]))
    rows.append("-" * w)
    for ln in bill["lines"]:
        name = f"{ln['qty']} x {ln['item_name']}"
        rows.append(f"{name[:w - 12]:<{w - 12}}{out(ln['line_total_pkr']):>12,}")
        for p in ln.get("parts") or []:                       # what a deal contains (per deal)
            rows.append(f"    {p['qty']} x {p['item_name']}"[:w])
    rows.append("-" * w)

    def row(label, value):
        rows.append(f"{label:<{w - 14}}{value:>14}")
    row("Subtotal", f"{out(a['subtotal']):,}")
    if bill.get("discount"):
        row("Discount", f"-{bill['discount']['amount']:,}")
        if not for_customer:
            rows.append(f"  ({bill['discount']['reason'][:w - 4]})")
    if bill.get("points"):
        row("Points used", f"-{out(money(bill['points'])):,}")
    if bill.get("tax_percent") is not None:
        row(f"{bill.get('tax_label') or 'Tax'} {bill['tax_percent']:g}%", f"{out(a['tax']):,}")
    if money(bill.get("delivery_fee") or 0):
        row("Delivery", f"{out(bill['delivery_fee']):,}")
    for c in bill.get("charges") or []:
        row((f"{c['label']} {c['value']:g}%" if c["kind"] == "percent" else c["label"])[:w - 14], f"{c['amount']:,}")
    row("TOTAL (PKR)", f"{out(a['total']):,}")
    for p in bill.get("payments", []):
        row(f"Paid {METHODS[p['method']]}", f"{p['amount']:,}")
        if p.get("tip"):
            row("  Tip", f"{p['tip']:,}")
        if p["method"] == "cash" and p.get("change"):
            row("  Change", f"{p['change']:,}")
    if bill["status"] == VOID:
        rows.append("*** VOID ***".center(w))
    elif a["balance"] > 0:
        row("BALANCE DUE", f"{out(a['balance']):,}")
    if bill.get("tax_percent") is None and not for_customer:
        rows.append("Tax not included (not configured).")
    end = "Thank you! Shukriya!" if footer is None else footer
    rows += ["-" * w] + [part.center(w) for part in _cut_lines(end, w) if end]
    return "\n".join(rows)


def _cut_lines(text: str, width: int) -> list:
    """A long header or footer line broken on spaces to the paper's width."""
    out, line = [], ""
    for word in str(text).split():
        while len(word) > width:
            if line:
                out.append(line)
                line = ""
            out.append(word[:width])
            word = word[width:]
        if line and len(line) + 1 + len(word) > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        out.append(line)
    return out


# ------------------------------------------------------------------ what the CUSTOMER may see (the customer app)
STATUS_LABELS = {UNPAID: "Unpaid", PARTIALLY_PAID: "Partly paid", PAID: "Paid", VOID: "Cancelled"}


def bill_for_order(db, order_no: str) -> dict | None:
    """The bill an order is on (with amounts), or None: not billed yet, or its bill was voided."""
    order = db[ORDERS].find_one({"_id": str(order_no or "").strip().upper()}, {"bill_no": 1})
    if not order or not order.get("bill_no"):
        return None
    bill = db[BILLS].find_one({"_id": order["bill_no"]})
    return _with_amounts(bill) if bill and bill["status"] != VOID else None


def bill_summary(bill: dict | None) -> dict | None:
    """The one-line version for the tracking screen and the account's order list."""
    if not bill:
        return None
    return {"bill_no": bill["bill_no"], "status": bill["status"], "status_label": STATUS_LABELS[bill["status"]],
            "total_pkr": bill["total"], "balance_pkr": bill["balance"], "orders": len(bill["order_nos"])}


def share_text(bill: dict) -> str:
    """The bill as a WhatsApp message (*bold* is WhatsApp's own). Like the printed one: nothing that is only for staff."""
    rows = ["*Urban Tandoor & Grill*", bill["branch_name"], f"Bill {bill['bill_no']}, {bill['created_at'][:10]}", ""]
    rows += [f"{ln['qty']} x {ln['item_name']}: PKR {out(ln['line_total_pkr']):,}" for ln in bill["lines"]] + [""]
    if bill.get("discount"):
        rows.append(f"Discount: -PKR {bill['discount']['amount']:,}")
    if bill.get("points"):
        rows.append(f"Points used: -PKR {out(money(bill['points'])):,}")
    if bill.get("tax_percent") is not None:
        rows.append(f"{bill.get('tax_label') or 'Tax'}: PKR {bill['tax']:,}")
    if money(bill.get("delivery_fee") or 0):
        rows.append(f"Delivery: PKR {bill['delivery_fee']:,}")
    rows += [f"{c['label']}{' %g%%' % c['value'] if c['kind'] == 'percent' else ''}: PKR {c['amount']:,}" for c in bill.get("charges") or []]
    rows.append(f"*Total: PKR {bill['total']:,}*")
    rows.append("Paid. Thank you! Shukriya!" if bill["status"] == PAID else f"Still to pay: PKR {bill['balance']:,}")
    if config.CUSTOMER_APP_URL:
        rows += ["", f"Order again: {config.CUSTOMER_APP_URL}"]
    return "\n".join(rows)


def customer_receipt(bill: dict) -> dict:
    """A bill as the CUSTOMER sees it: no staff names, approvals, discount reasons or payment references."""
    lines = [{"qty": ln["qty"], "item": ln["item_name"], "size": ln.get("size"),
              "add_ons": [a["name"] for a in ln.get("add_ons") or []], "line_total_pkr": ln["line_total_pkr"],
              **({"includes": [f"{p['qty']} x {p['item_name']}" for p in ln["parts"]]} if ln.get("parts") else {})}
             for ln in bill["lines"]]
    refunded = {r["payment_id"] for r in bill.get("refunds", [])}
    payments = [{"method": METHODS[p["method"]], "amount_pkr": p["amount"], "tip_pkr": p.get("tip") or 0,
                 "change_pkr": p.get("change") or 0, "at": p["at"]}
                for p in bill.get("payments", []) if p["payment_id"] not in refunded]
    tax = ({"label": bill.get("tax_label") or "Tax", "percent": bill["tax_percent"], "amount_pkr": bill["tax"]}
           if bill.get("tax_percent") is not None else None)
    return {"bill_no": bill["bill_no"], "status": bill["status"], "status_label": STATUS_LABELS[bill["status"]],
            "restaurant": "Urban Tandoor & Grill", "branch": bill["branch_name"], "customer": bill["customer"],
            "order_nos": bill["order_nos"], "table_nos": bill.get("table_nos"),
            "created_at": bill["created_at"], "paid_at": bill.get("paid_at"), "lines": lines,
            "subtotal_pkr": bill["subtotal"],
            "discount_pkr": (bill.get("discount") or {}).get("amount") or 0,
            "points_pkr": bill.get("points") or 0, "tax": tax, "delivery_fee_pkr": bill.get("delivery_fee") or 0,
            "charges": [{"label": c["label"], "percent": c["value"] if c["kind"] == "percent" else None, "amount_pkr": c["amount"]}
                        for c in bill.get("charges") or []],
            "total_pkr": bill["total"], "paid_pkr": bill["paid"], "tips_pkr": bill["tips"], "balance_pkr": bill["balance"],
            "payments": payments, "text": receipt_text(bill, for_customer=True)}

