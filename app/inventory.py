"""
INVENTORY - stock levels, deliveries, wastage, corrections, stock counts and purchase orders. ONE place for the rules.

Every ingredient at every branch has one row in `branch_stock` (_id "UTG-KHI-001:ING001"):

    on_hand    what is physically in the store
    reserved   part of on_hand already promised to open orders (taken when an order is placed, see app/orders.py)
    available  on_hand - reserved: what can still be sold, wasted or promised        (dishes are made from THIS)
    received / consumed / wastage / adjustment   running totals, for reports

Every change is ALSO written to `stock_movements` (MOV-2026-000001 ...), so you can always explain a number:
on_hand today = opening + every movement since. Movement types written here:

    RECEIPT            a supplier delivery (deliveries: GRN-2026-000001)            +
    WASTAGE            spoiled, expired, dropped ...                                 -
    ADJUSTMENT         a correction with a reason (entry mistake, found stock ...)   + or -
    COUNT_ADJUSTMENT   the difference found by a stock count (COUNT-2026-000001)     + or -
    ORDER_CONSUMPTION  written by app/orders.py when an order is completed           -

Rules (each one is a check in the code below):
* Nothing can make `available` negative, except a stock COUNT (the count is the truth: if the shelf is empty it is empty).
  Every decrease is ONE conditional update ("only if enough is available"), like the order reservations.
* Wastage and corrections worth more than INV_APPROVAL_PKR need a manager's approval (an Approval from app/staff.py).
* A stock count is "blind": the people counting never see the expected number. A manager approves the result, and only
  then is stock set to the counted amounts. One open count per branch (count_locks, like day_locks).
* Purchase orders: DRAFT -> APPROVED (manager) -> SENT -> PARTIAL -> RECEIVED, or CANCELLED (nothing received yet) or
  CLOSED (part received, the rest is not coming). Only DRAFT orders can be edited. Receiving books a delivery.
* Quantities are worked out with Decimal and kept to 3 decimals (grams, millilitres); money to 2 decimals.
"""
import logging
import math
import secrets
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from pymongo import ReturnDocument

from chatbot.clock import now_pkt
from . import activity
from . import config
from . import staff as staff_service
from .availability import max_portions
from .common import branch_names, clean, find_branch, iso
from .money import ApprovalError, clean_reason, money, out
from .numbering import insert_numbered

log = logging.getLogger(__name__)

STOCK, MOVES, DELIVERIES, POS, COUNTS, COUNT_LOCKS = (
    "branch_stock", "stock_movements", "deliveries", "purchase_orders", "stock_counts", "count_locks")
OK, REORDER, OUT = "OK", "REORDER", "OUT"
STATUS_TEXT = {OK: "OK", REORDER: "Low: reorder", OUT: "Out"}

WASTE_REASONS = ("Spoiled", "Expired", "Dropped or spilled", "Cooking mistake", "Returned by guest", "Other")
ADJUST_REASONS = ("Entry mistake", "Found extra stock", "Stock missing", "Moved to the other branch", "Other")

DRAFT, APPROVED, SENT, PARTIAL, RECEIVED, CLOSED, CANCELLED = (
    "DRAFT", "APPROVED", "SENT", "PARTIAL", "RECEIVED", "CLOSED", "CANCELLED")
PO_OPEN = (DRAFT, APPROVED, SENT, PARTIAL)
PO_TEXT = {DRAFT: "Draft", APPROVED: "Approved", SENT: "Sent to supplier", PARTIAL: "Part received", RECEIVED: "Received",
           CLOSED: "Closed (rest not coming)", CANCELLED: "Cancelled"}
COUNT_OPEN, COUNT_FINISHED, COUNT_CANCELLED = "OPEN", "FINISHED", "CANCELLED"

Q3 = Decimal("0.001")


class InventoryError(Exception):
    """A rule was broken. The message is written to be shown to a staff member as it is."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- numbers
def qty(value, what: str = "Quantity") -> Decimal:
    try:
        return Decimal(str(value if value is not None else 0)).quantize(Q3, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        raise InventoryError(f"{what} '{value}' is not a number.")


def qout(value) -> int | float:
    """Decimal/float -> a tidy JSON number: 12 instead of 12.000, 3.62 instead of 3.6199999999999997."""
    d = Decimal(str(value if value is not None else 0)).quantize(Q3, rounding=ROUND_HALF_UP)
    return int(d) if d == d.to_integral_value() else float(d)


def _positive(value, what="Quantity") -> Decimal:
    q = qty(value, what)
    if q <= 0:
        raise InventoryError(f"{what} must be more than 0.")
    return q


def _sid(branch_id: str, ingredient_id: str) -> str:
    return f"{branch_id}:{ingredient_id}"


def _year(now: datetime) -> int:
    return now.year


# ---------------------------------------------------------------- reading stock
def status_of(available, reorder_level) -> str:
    a = qty(available)
    if a <= 0:
        return OUT
    if reorder_level is not None and a <= qty(reorder_level):
        return REORDER
    return OK


def _suggested(row: dict, unit: str | None) -> Decimal:
    """How much to buy to get back to the target. Whole numbers for pieces; 0.1 steps for kg and litres."""
    target = row.get("target_stock")
    if target is None or status_of(row.get("available"), row.get("reorder_level")) == OK:
        return Decimal(0)
    need = qty(target) - qty(row.get("on_hand"))
    if need <= 0:
        return Decimal(0)
    step = Decimal(1) if (unit or "").lower() in ("pcs", "pc", "piece", "pieces") else Decimal("0.1")
    return (Decimal(math.ceil(need / step)) * step).quantize(Q3)


def _unit(db, ingredient_id: str) -> str | None:
    return (db["ingredients"].find_one({"_id": ingredient_id}, {"unit": 1}) or {}).get("unit")


def _name(db, ingredient_id: str) -> str:
    return (db["ingredients"].find_one({"_id": ingredient_id}, {"ingredient_name": 1}) or {}).get("ingredient_name", ingredient_id)


def _ing_id(value) -> str:
    return str(value or "").strip().upper()


def _branch(db, text) -> dict:
    branch = find_branch(db, text)
    if branch is None:
        raise InventoryError(f"Unknown branch '{text}'. We have: {branch_names(db)}.", 404)
    return branch


def _ingredients(db) -> dict:
    return {i["_id"]: i for i in db["ingredients"].find()}


def _suppliers(db) -> dict:
    return {s["_id"]: s for s in db["suppliers"].find()}


def _view_row(row: dict, ing: dict, suppliers: dict) -> dict:
    unit = ing.get("unit")
    cost = money(row.get("unit_cost_pkr") if row.get("unit_cost_pkr") is not None else ing.get("unit_cost_pkr"))
    on_hand = qty(row.get("on_hand"))
    status = status_of(row.get("available"), row.get("reorder_level"))
    supplier_id = ing.get("supplier_id")
    return {"ingredient_id": row["ingredient_id"], "name": ing.get("ingredient_name", row["ingredient_id"]),
            "category": ing.get("category"), "unit": unit, "on_hand": qout(on_hand), "reserved": qout(row.get("reserved")),
            "available": qout(row.get("available")), "reorder_level": row.get("reorder_level"),
            "target_stock": row.get("target_stock"), "status": status, "status_text": STATUS_TEXT[status],
            "unit_cost": out(cost), "value": out(cost * max(on_hand, Decimal(0))),
            "suggested_buy": qout(_suggested(row, unit)), "supplier_id": supplier_id,
            "supplier": (suppliers.get(supplier_id) or {}).get("supplier_name")}


def stock_view(db, branch_id: str, *, category=None, status=None, search=None) -> dict:
    """Every ingredient at one branch: OUT first, then low, then OK. Plus totals for the top of the screen."""
    ings, sups = _ingredients(db), _suppliers(db)
    rows = [_view_row(r, ings.get(r["ingredient_id"], {}), sups) for r in db[STOCK].find({"branch_id": branch_id})]
    categories = sorted({r["category"] for r in rows if r["category"]})
    totals = {"items": len(rows), "value": out(sum((money(r["value"]) for r in rows), money(0))),
              "reorder": sum(r["status"] == REORDER for r in rows), "out": sum(r["status"] == OUT for r in rows)}
    if category:
        rows = [r for r in rows if r["category"] == category]
    if status:
        rows = [r for r in rows if r["status"] == status]
    if search:
        s = str(search).lower()
        rows = [r for r in rows if s in r["name"].lower() or s in r["ingredient_id"].lower()]
    order = {OUT: 0, REORDER: 1, OK: 2}
    rows.sort(key=lambda r: (order[r["status"]], r["category"] or "", r["name"]))
    return {"branch_id": branch_id, "rows": rows, "totals": totals, "categories": categories}


def stock_item(db, branch_id: str, ingredient_id: str) -> dict:
    row = db[STOCK].find_one({"_id": _sid(branch_id, ingredient_id)})
    if row is None:
        raise InventoryError(f"No stock row for {ingredient_id} at this branch.", 404)
    return _view_row(row, db["ingredients"].find_one({"_id": ingredient_id}) or {}, _suppliers(db))


def affected_dishes(db, branch_id: str) -> list:
    """Dishes that are sold out or nearly sold out because of stock, with the ingredient that limits them."""
    available = {s["ingredient_id"]: s.get("available") for s in db[STOCK].find({"branch_id": branch_id})}
    ings = _ingredients(db)
    found = []
    for item in db["menu_items"].find({"branches.branch_id": branch_id}).sort("_id"):
        offer = next(b for b in item["branches"] if b["branch_id"] == branch_id)
        if offer.get("enabled_for_order") != "Yes" or not item.get("recipe"):
            continue
        portions = max_portions(item["recipe"], available)
        if portions is None or portions >= 10:
            continue
        limiting = min(item["recipe"], key=lambda ln: max_portions([ln], available))
        found.append({"menu_id": item["_id"], "dish": item["item_name"], "portions_left": portions,
                      "status": "SOLD OUT" if portions <= 0 else "LOW",
                      "because_of": ings.get(limiting["ingredient_id"], {}).get("ingredient_name", limiting["ingredient_id"])})
    return sorted(found, key=lambda d: (d["portions_left"], d["dish"]))


def list_movements(db, branch_id: str, *, ingredient_id=None, kind=None, date_from=None, date_to=None,
                   limit: int = 200) -> list:
    query: dict = {"branch_id": branch_id}
    if ingredient_id:
        query["ingredient_id"] = ingredient_id
    if kind:
        query["movement_type"] = kind
    if date_from or date_to:
        query["movement_date"] = {**({"$gte": date_from} if date_from else {}), **({"$lte": date_to} if date_to else {})}
    rows = db[MOVES].find(query, {"_id": 0}).sort([("movement_date", -1), ("created_at", -1)]).limit(max(1, min(limit, 2000)))
    return list(rows)


# ---------------------------------------------------------------- one stock change = stock row + movement
def _change(db, *, branch_id: str, ingredient_id: str, kind: str, delta: Decimal, counter: str, ref: str | None,
            reason: str, by: str, now: datetime, approved_by: str | None = None) -> dict:
    """Apply `delta` to on_hand and available (and to the running total `counter`), then record the movement.
    A decrease is refused unless enough is available (one conditional update, so two people can never both take the
    last kilo). If writing the movement fails, the stock change is undone, so the two always agree."""
    sid = _sid(branch_id, ingredient_id)
    row = db[STOCK].find_one({"_id": sid})
    if row is None:
        raise InventoryError(f"{ingredient_id} is not stocked at this branch.", 404)
    unit = _unit(db, ingredient_id)
    d = float(delta)
    condition = {"_id": sid}
    if delta < 0:
        condition["available"] = {"$gte": -d - 1e-9}
    total_change = abs(d) if counter in ("received", "wastage") else d
    if db[STOCK].update_one(condition, {"$inc": {"on_hand": d, "available": d, counter: total_change},
                                       "$set": {"updated_at": iso(now)}}).modified_count == 0:
        fresh = db[STOCK].find_one({"_id": sid}) or {}
        held = qout(fresh.get("reserved"))
        raise InventoryError(f"Only {qout(fresh.get('available'))} {unit or ''} of {_name(db, ingredient_id)} is free"
                             + (f" ({held} more is held for open orders)" if held else "") + ". Nothing was changed.", 409)
    cost = money(row.get("unit_cost_pkr") or 0)
    move = {"movement_date": now.date().isoformat(), "branch_id": branch_id, "ingredient_id": ingredient_id,
            "movement_type": kind, "qty_signed": qout(delta), "unit": unit, "reference": ref,
            "reason": reason, "data_type": "LIVE", "unit_cost_pkr": out(cost), "value_pkr": out(cost * delta),
            "by": by, "approved_by": approved_by, "created_at": iso(now), "updated_at": iso(now)}
    try:
        insert_numbered(db, MOVES, move, counter="stock_movements", prefix="MOV", year=_year(now),
                        number_field="movement_id", error_cls=lambda m: InventoryError(m, 503))
    except Exception:
        db[STOCK].update_one({"_id": sid}, {"$inc": {"on_hand": -d, "available": -d, counter: -total_change}})
        raise
    refresh_row(db, sid)
    return move


def refresh_row(db, sid: str) -> None:
    """Keep the stored status / value / suggested-buy fields in step (the API's /branch-stock shows them)."""
    row = db[STOCK].find_one({"_id": sid})
    if row is None:
        return
    unit = _unit(db, row["ingredient_id"])
    db[STOCK].update_one({"_id": sid}, {"$set": {
        "stock_status": status_of(row.get("available"), row.get("reorder_level")),
        "stock_value_pkr": out(money(row.get("unit_cost_pkr") or 0) * max(qty(row.get("on_hand")), Decimal(0))),
        "suggested_buy": qout(_suggested(row, unit))}})


def _value(db, branch_id: str, ingredient_id: str, amount: Decimal) -> Decimal:
    row = db[STOCK].find_one({"_id": _sid(branch_id, ingredient_id)}, {"unit_cost_pkr": 1}) or {}
    return money(row.get("unit_cost_pkr") or 0) * abs(amount)


def _check_free(db, branch_id: str, ingredient_id: str, amount: Decimal) -> None:
    """Say 'not enough' BEFORE asking for a manager's approval (the conditional update in _change() still guards races)."""
    stock_row = db[STOCK].find_one({"_id": _sid(branch_id, ingredient_id)})
    if stock_row is None:
        raise InventoryError(f"{ingredient_id} is not stocked at this branch.", 404)
    if amount > qty(stock_row.get("available")):
        held = qout(stock_row.get("reserved"))
        raise InventoryError(f"Only {qout(stock_row.get('available'))} {_unit(db, ingredient_id) or ''} of "
                             f"{_name(db, ingredient_id)} is free" + (f" ({held} more is held for open orders)" if held else "")
                             + ". Nothing was changed.", 409)


def _approval_if_big(db, value: Decimal, approved_by, manager_code=None):
    """Above INV_APPROVAL_PKR a manager must approve (app/staff.py). Below it nothing is needed. -> approver name or None."""
    if value <= money(config.INV_APPROVAL_PKR):
        return None
    try:
        return staff_service.approver_name(db, approved_by, manager_code, "inventory.approve")
    except ApprovalError as exc:
        raise InventoryError(f"This is worth PKR {out(value):,} (more than {config.INV_APPROVAL_PKR:,.0f}). {exc}", 403)


def _reason(reason, choices, detail) -> str:
    reason = clean(reason, 40)
    if reason not in choices:
        raise InventoryError(f"Choose a reason: {', '.join(choices)}.")
    detail = clean(detail, 120)
    if reason == "Other" and len(detail) < 3:
        raise InventoryError("Say what happened (a few words) when the reason is 'Other'.")
    return f"{reason}: {detail}" if detail else reason


# ---------------------------------------------------------------- wastage and corrections
def record_wastage(db, *, branch, ingredient_id, quantity, reason, detail=None, approved_by=None, manager_code=None,
                   by: str = "staff", now_fn=now_pkt) -> dict:
    b = _branch(db, branch)
    ingredient_id = _ing_id(ingredient_id)
    amount = _positive(quantity)
    why = _reason(reason, WASTE_REASONS, detail)
    _check_free(db, b["_id"], ingredient_id, amount)
    value = _value(db, b["_id"], ingredient_id, amount)
    approver = _approval_if_big(db, value, approved_by, manager_code)
    now = now_fn()
    move = _change(db, branch_id=b["_id"], ingredient_id=ingredient_id, kind="WASTAGE", delta=-amount, counter="wastage",
                   ref=None, reason=why, by=clean(by) or "staff", now=now, approved_by=approver)
    activity.log(db, "inventory.wastage", by=by, branch_id=b["_id"], ref=move["movement_id"], now=now,
                 detail=f"{ingredient_id} -{qout(amount)} {move['unit'] or ''} ({why}), PKR {out(value):,}"
                        + (f", approved by {approver}" if approver else ""))
    return move


def adjust_stock(db, *, branch, ingredient_id, change, reason, detail=None, approved_by=None, manager_code=None,
                 by: str = "staff", now_fn=now_pkt) -> dict:
    """A correction: + adds stock (found extra, entry mistake), - takes it away (missing, moved to the other branch)."""
    b = _branch(db, branch)
    ingredient_id = _ing_id(ingredient_id)
    delta = qty(change, "Change")
    if delta == 0:
        raise InventoryError("The change cannot be 0.")
    why = _reason(reason, ADJUST_REASONS, detail)
    if delta < 0:
        _check_free(db, b["_id"], ingredient_id, -delta)
    value = _value(db, b["_id"], ingredient_id, delta)
    approver = _approval_if_big(db, value, approved_by, manager_code)
    now = now_fn()
    move = _change(db, branch_id=b["_id"], ingredient_id=ingredient_id, kind="ADJUSTMENT", delta=delta,
                   counter="adjustment", ref=None, reason=why, by=clean(by) or "staff", now=now, approved_by=approver)
    activity.log(db, "inventory.adjusted", by=by, branch_id=b["_id"], ref=move["movement_id"], now=now,
                 detail=f"{ingredient_id} {'+' if delta > 0 else ''}{qout(delta)} ({why})"
                        + (f", approved by {approver}" if approver else ""))
    return move


# ---------------------------------------------------------------- deliveries
def _delivery_lines(db, branch_id: str, lines) -> list:
    if not lines:
        raise InventoryError("Add at least one item to the delivery.")
    ings, found, seen = _ingredients(db), [], set()
    for ln in lines:
        ing_id = _ing_id(ln.get("ingredient_id"))
        if ing_id not in ings:
            raise InventoryError(f"Unknown ingredient '{ln.get('ingredient_id')}'.", 404)
        if ing_id in seen:
            raise InventoryError(f"{ings[ing_id]['ingredient_name']} is listed twice. Put it on one line.")
        seen.add(ing_id)
        if db[STOCK].find_one({"_id": _sid(branch_id, ing_id)}, {"_id": 1}) is None:
            raise InventoryError(f"{ings[ing_id]['ingredient_name']} is not stocked at this branch.", 404)
        amount = _positive(ln.get("qty"), f"Quantity of {ings[ing_id]['ingredient_name']}")
        cost = ln.get("unit_cost")
        stock_cost = (db[STOCK].find_one({"_id": _sid(branch_id, ing_id)}, {"unit_cost_pkr": 1}) or {}).get("unit_cost_pkr")
        unit_cost = money(cost if cost not in (None, "") else (stock_cost or ings[ing_id].get("unit_cost_pkr") or 0))
        if unit_cost < 0:
            raise InventoryError("A unit cost cannot be negative.")
        found.append({"ingredient_id": ing_id, "name": ings[ing_id]["ingredient_name"], "unit": ings[ing_id].get("unit"),
                      "qty": qout(amount), "unit_cost": out(unit_cost), "value": out(unit_cost * amount)})
    return found


def receive_delivery(db, *, branch, lines, supplier_id=None, po_no=None, note=None, by: str = "staff",
                     now_fn=now_pkt) -> dict:
    """Book a delivery: stock goes up, each line becomes a RECEIPT movement, and the unit cost becomes the weighted
    average of what was on the shelf and what just arrived (so stock value and food cost follow real prices)."""
    b = _branch(db, branch)
    supplier = db["suppliers"].find_one({"_id": supplier_id}) if supplier_id else None
    if supplier_id and supplier is None:
        raise InventoryError(f"Unknown supplier '{supplier_id}'.", 404)
    items = _delivery_lines(db, b["_id"], lines)
    now = now_fn()
    doc = {"branch_id": b["_id"], "branch_name": b["branch_name"], "supplier_id": supplier_id,
           "supplier_name": (supplier or {}).get("supplier_name"), "po_no": po_no, "lines": items,
           "total_value": out(sum((money(i["value"]) for i in items), money(0))), "note": clean(note, 200) or None,
           "received_by": clean(by) or "staff", "received_at": iso(now), "business_date": now.date().isoformat()}
    insert_numbered(db, DELIVERIES, doc, counter="deliveries", prefix="GRN", year=_year(now), number_field="delivery_no",
                    error_cls=lambda m: InventoryError(m, 503))
    for item in items:
        sid = _sid(b["_id"], item["ingredient_id"])
        row = db[STOCK].find_one({"_id": sid})
        have = max(qty(row.get("on_hand")), Decimal(0))
        old_cost, new_cost, amount = money(row.get("unit_cost_pkr") or 0), money(item["unit_cost"]), qty(item["qty"])
        average = money((have * old_cost + amount * new_cost) / (have + amount)) if have + amount > 0 else new_cost
        db[STOCK].update_one({"_id": sid}, {"$set": {"unit_cost_pkr": out(average)}})
        _change(db, branch_id=b["_id"], ingredient_id=item["ingredient_id"], kind="RECEIPT", delta=amount,
                counter="received", ref=doc["delivery_no"], reason=f"Delivery from {doc['supplier_name'] or 'supplier'}"
                + (f" ({po_no})" if po_no else ""), by=doc["received_by"], now=now)
    activity.log(db, "inventory.received", by=by, branch_id=b["_id"], ref=doc["delivery_no"], now=now,
                 detail=f"{len(items)} item(s), PKR {doc['total_value']:,}" + (f" from {doc['supplier_name']}" if supplier else "")
                        + (f" for {po_no}" if po_no else ""))
    return {k: v for k, v in doc.items() if k != "_id"}


def list_deliveries(db, branch_id: str, limit: int = 50) -> list:
    return list(db[DELIVERIES].find({"branch_id": branch_id}, {"_id": 0}).sort("_id", -1).limit(limit))


# ---------------------------------------------------------------- purchase orders
def _po(db, po_no: str) -> dict:
    po = db[POS].find_one({"_id": str(po_no or "").strip().upper()})
    if po is None:
        raise InventoryError(f"No purchase order {po_no}.", 404)
    return po


def public_po(po: dict) -> dict:
    view = {k: v for k, v in po.items() if k != "_id"}
    view["status_text"] = PO_TEXT[po["status"]]
    view["outstanding"] = [{"ingredient_id": ln["ingredient_id"], "name": ln["name"], "unit": ln["unit"],
                            "qty": qout(max(qty(ln["qty"]) - qty(ln.get("received_qty")), Decimal(0)))}
                           for ln in po["lines"] if qty(ln.get("received_qty")) < qty(ln["qty"])]
    return view


def get_po(db, po_no: str) -> dict:
    return public_po(_po(db, po_no))


def list_pos(db, branch_id: str | None = None, statuses=None, limit: int = 100) -> list:
    query: dict = {}
    if branch_id:
        query["branch_id"] = branch_id
    if statuses:
        query["status"] = {"$in": list(statuses)}
    return [public_po(p) for p in db[POS].find(query).sort("_id", -1).limit(limit)]


def _on_order(db, branch_id: str) -> dict:
    """{ingredient_id: quantity still to arrive} from open purchase orders."""
    waiting: dict = {}
    for po in db[POS].find({"branch_id": branch_id, "status": {"$in": list(PO_OPEN)}}):
        for ln in po["lines"]:
            rest = qty(ln["qty"]) - qty(ln.get("received_qty"))
            if rest > 0:
                waiting[ln["ingredient_id"]] = waiting.get(ln["ingredient_id"], Decimal(0)) + rest
    return waiting


def suggestions(db, branch_id: str) -> list:
    """Low and out-of-stock items, grouped by supplier, with what to buy to reach the target. Items already on an open
    purchase order are reduced by what is still to arrive, so you never order the same thing twice."""
    waiting = _on_order(db, branch_id)
    groups: dict = {}
    for r in stock_view(db, branch_id)["rows"]:
        buy = qty(r["suggested_buy"]) - waiting.get(r["ingredient_id"], Decimal(0))
        if r["status"] == OK or buy <= 0:
            continue
        g = groups.setdefault(r["supplier_id"] or "-", {"supplier_id": r["supplier_id"], "supplier": r["supplier"] or "No supplier set",
                                                        "lines": [], "total": money(0)})
        line_value = money(r["unit_cost"]) * buy
        g["lines"].append({"ingredient_id": r["ingredient_id"], "name": r["name"], "unit": r["unit"], "status": r["status"],
                           "available": r["available"], "target_stock": r["target_stock"],
                           "on_order": qout(waiting.get(r["ingredient_id"], 0)), "qty": qout(buy),
                           "unit_cost": r["unit_cost"], "value": out(line_value)})
        g["total"] += line_value
    return [{**g, "total": out(g["total"])} for g in sorted(groups.values(), key=lambda g: g["supplier"])]


def _step(unit: str | None) -> Decimal:
    return Decimal(1) if (unit or "").lower() in ("pcs", "pc", "piece", "pieces") else Decimal("0.1")


def reorder_plan(db, branch_id: str, *, until=None, history_days: int = 14, now_fn=now_pkt) -> dict:
    """What to buy so nothing runs out before `until` (YYYY-MM-DD, default: 3 days from today).
    How fast each ingredient is used = what completed orders used in the last `history_days` days, per day. An item is on
    the plan when it is already low/out, OR when at that speed what is available now will not last until `until`.
    The amount brings it back to its target stock, minus what open purchase orders still have to bring (never twice).
    Read-only: create_pos_from_plan() turns the plan into DRAFT purchase orders."""
    today = now_fn().date()
    try:
        last_day = date.fromisoformat(str(until)) if until else today + timedelta(days=3)
    except ValueError:
        raise InventoryError("The date must look like 2026-12-31.")
    if not today <= last_day <= today + timedelta(days=60):
        raise InventoryError("Plan for a date from today up to 60 days ahead.")
    ahead = max((last_day - today).days, 1)
    since = (today - timedelta(days=history_days)).isoformat()
    used: dict = {}
    for m in db[MOVES].find({"branch_id": branch_id, "movement_type": "ORDER_CONSUMPTION",
                             "movement_date": {"$gte": since, "$lt": today.isoformat()}},
                            {"ingredient_id": 1, "qty_signed": 1}):
        used[m["ingredient_id"]] = used.get(m["ingredient_id"], Decimal(0)) - qty(m.get("qty_signed"))
    waiting = _on_order(db, branch_id)
    lines, groups, covered = [], {}, []
    for r in stock_view(db, branch_id)["rows"]:
        per_day = used.get(r["ingredient_id"], Decimal(0)) / history_days
        available = qty(r["available"])
        days_left = (available / per_day) if per_day > 0 else None
        on_order = waiting.get(r["ingredient_id"], Decimal(0))
        runs_short = days_left is not None and available + on_order < per_day * ahead
        if r["status"] == OK and not runs_short:
            continue
        target = qty(r["target_stock"]) if r.get("target_stock") is not None else qty(r["reorder_level"] or 0) * 2
        need = max(target, per_day * (ahead + 1)) - qty(r["on_hand"]) - on_order
        step = _step(r["unit"])
        buy = (Decimal(math.ceil(need / step)) * step).quantize(Q3) if need > 0 else Decimal(0)
        if buy <= 0:
            if on_order > 0:                       # low, but an open purchase order already brings enough
                covered.append({"name": r["name"], "unit": r["unit"], "status": r["status_text"], "available": r["available"],
                                "on_order": qout(on_order), "supplier": r["supplier"]})
            continue
        value = money(r["unit_cost"]) * buy
        line = {"ingredient_id": r["ingredient_id"], "name": r["name"], "unit": r["unit"], "status": r["status_text"],
                "available": r["available"], "used_per_day": qout(per_day.quantize(Q3)),
                "days_left": float(round(days_left, 1)) if days_left is not None else None,
                "runs_out_on": (today + timedelta(days=int(days_left))).isoformat() if days_left is not None else None,
                "on_order": qout(on_order), "buy": qout(buy), "unit_cost": r["unit_cost"], "value": out(value),
                "supplier_id": r["supplier_id"], "supplier": r["supplier"] or "No supplier set"}
        lines.append(line)
        g = groups.setdefault(r["supplier_id"] or "-", {"supplier_id": r["supplier_id"], "supplier": line["supplier"],
                                                        "items": 0, "total": money(0)})
        g["items"] += 1
        g["total"] += value
    lines.sort(key=lambda ln: (ln["days_left"] if ln["days_left"] is not None else -1, ln["name"]))
    return {"branch_id": branch_id, "until": last_day.isoformat(), "history_days": history_days, "lines": lines,
            "by_supplier": [{**g, "total": out(g["total"])} for g in sorted(groups.values(), key=lambda g: g["supplier"])],
            "total": out(sum((money(ln["value"]) for ln in lines), money(0))), "already_on_order": covered}


def create_pos_from_plan(db, *, branch, until=None, by: str = "staff", note=None, now_fn=now_pkt) -> list:
    """One DRAFT purchase order per supplier from reorder_plan(). Nothing is approved or sent: a manager checks them."""
    b = _branch(db, branch)
    plan = reorder_plan(db, b["_id"], until=until, now_fn=now_fn)
    made = []
    for g in plan["by_supplier"]:
        if not g["supplier_id"]:
            continue
        made.append(create_po(db, branch=b["_id"], supplier_id=g["supplier_id"], by=by, now_fn=now_fn,
                              note=note or f"Made from the reorder plan (stock to last until {plan['until']})",
                              lines=[{"ingredient_id": ln["ingredient_id"], "qty": ln["buy"], "unit_cost": ln["unit_cost"]}
                                     for ln in plan["lines"] if ln["supplier_id"] == g["supplier_id"]]))
    if not made:
        raise InventoryError("Nothing needs ordering: nothing is low or running out by then (or it is already on order).", 409)
    return made


def _po_lines(db, branch_id: str, lines) -> list:
    return [{**ln, "received_qty": 0} for ln in _delivery_lines(db, branch_id, lines)]


def create_po(db, *, branch, supplier_id, lines, note=None, by: str = "staff", now_fn=now_pkt) -> dict:
    b = _branch(db, branch)
    supplier = db["suppliers"].find_one({"_id": supplier_id})
    if supplier is None:
        raise InventoryError(f"Unknown supplier '{supplier_id}'.", 404)
    items = _po_lines(db, b["_id"], lines)
    now = now_fn()
    doc = {"branch_id": b["_id"], "branch_name": b["branch_name"], "supplier_id": supplier_id,
           "supplier_name": supplier["supplier_name"], "status": DRAFT, "lines": items,
           "total": out(sum((money(i["value"]) for i in items), money(0))), "note": clean(note, 200) or None,
           "created_by": clean(by) or "staff", "created_at": iso(now), "updated_at": iso(now), "version": 1,
           "history": [{"status": DRAFT, "at": iso(now), "by": clean(by) or "staff", "note": None}]}
    insert_numbered(db, POS, doc, counter="purchase_orders", prefix="PO", year=_year(now), number_field="po_no",
                    error_cls=lambda m: InventoryError(m, 503))
    activity.log(db, "po.created", by=by, branch_id=b["_id"], ref=doc["po_no"], now=now,
                 detail=f"{supplier['supplier_name']}: {len(items)} item(s), PKR {doc['total']:,}")
    return public_po(doc)


def create_pos_from_suggestions(db, *, branch, by: str = "staff", now_fn=now_pkt) -> list:
    """One DRAFT purchase order per supplier with everything that is low. A manager checks and approves them."""
    b = _branch(db, branch)
    made = []
    for group in suggestions(db, b["_id"]):
        if not group["supplier_id"]:
            continue
        made.append(create_po(db, branch=b["_id"], supplier_id=group["supplier_id"], by=by, now_fn=now_fn,
                              lines=[{"ingredient_id": ln["ingredient_id"], "qty": ln["qty"], "unit_cost": ln["unit_cost"]}
                                     for ln in group["lines"]], note="Made from the reorder suggestions"))
    if not made:
        raise InventoryError("Nothing needs ordering: no item is below its reorder level (or it is already on order).", 409)
    return made


def _save_po(db, po: dict, changes: dict, entry: dict, now: datetime, statuses) -> dict:
    """Optimistic update: only if nobody else changed this order since we read it (same version, expected status)."""
    result = db[POS].find_one_and_update(
        {"_id": po["_id"], "version": po["version"], "status": {"$in": list(statuses)}},
        {"$set": {**changes, "updated_at": iso(now)}, "$inc": {"version": 1}, "$push": {"history": entry}},
        return_document=ReturnDocument.AFTER)
    if result is None:
        raise InventoryError(f"{po['_id']} was changed by someone else just now. Open it again and retry.", 409)
    return result


def update_po_lines(db, po_no, *, lines, note=None, by: str = "staff", now_fn=now_pkt) -> dict:
    po = _po(db, po_no)
    if po["status"] != DRAFT:
        raise InventoryError(f"{po['_id']} is {PO_TEXT[po['status']].lower()}; only drafts can be changed.", 409)
    items = _po_lines(db, po["branch_id"], lines)
    now = now_fn()
    saved = _save_po(db, po, {"lines": items, "total": out(sum((money(i["value"]) for i in items), money(0))),
                              **({"note": clean(note, 200)} if note is not None else {})},
                     {"status": DRAFT, "at": iso(now), "by": clean(by) or "staff", "note": "lines changed"}, now, [DRAFT])
    return public_po(saved)


def approve_po(db, po_no, *, approved_by=None, manager_code=None, by: str = "staff", now_fn=now_pkt) -> dict:
    po = _po(db, po_no)
    if po["status"] != DRAFT:
        raise InventoryError(f"{po['_id']} is {PO_TEXT[po['status']].lower()}, not a draft.", 409)
    try:
        approver = staff_service.approver_name(db, approved_by, manager_code, "purchasing.approve")
    except ApprovalError as exc:
        raise InventoryError(str(exc), 403)
    now = now_fn()
    saved = _save_po(db, po, {"status": APPROVED, "approved_by": approver, "approved_at": iso(now)},
                     {"status": APPROVED, "at": iso(now), "by": clean(by) or "staff", "note": f"approved by {approver}"},
                     now, [DRAFT])
    activity.log(db, "po.approved", by=by, branch_id=po["branch_id"], ref=po["_id"], now=now,
                 detail=f"PKR {po['total']:,}, approved by {approver}")
    return public_po(saved)


def send_po(db, po_no, *, by: str = "staff", now_fn=now_pkt) -> dict:
    po = _po(db, po_no)
    if po["status"] != APPROVED:
        raise InventoryError(f"Only an approved order can be sent ({po['_id']} is {PO_TEXT[po['status']].lower()}).", 409)
    now = now_fn()
    saved = _save_po(db, po, {"status": SENT, "sent_at": iso(now)},
                     {"status": SENT, "at": iso(now), "by": clean(by) or "staff", "note": None}, now, [APPROVED])
    activity.log(db, "po.sent", by=by, branch_id=po["branch_id"], ref=po["_id"], now=now, detail=po["supplier_name"])
    return public_po(saved)


def receive_po(db, po_no, *, lines, note=None, by: str = "staff", now_fn=now_pkt) -> dict:
    """Book what arrived against an approved/sent order. Partial deliveries are fine; more than ordered is allowed too
    (the supplier sent extra) and is shown on the delivery. Returns {"po": ..., "delivery": ...}."""
    po = _po(db, po_no)
    if po["status"] not in (APPROVED, SENT, PARTIAL):
        raise InventoryError(f"{po['_id']} is {PO_TEXT[po['status']].lower()}: nothing can be received on it.", 409)
    on_po = {ln["ingredient_id"]: ln for ln in po["lines"]}
    wanted = [ln for ln in lines if qty(ln.get("qty")) > 0]
    stray = [str(ln.get("ingredient_id")) for ln in wanted if str(ln.get("ingredient_id") or "").upper() not in on_po]
    if stray:
        raise InventoryError(f"Not on {po['_id']}: {', '.join(stray)}. Book extra items as a separate delivery.")
    for ln in wanted:
        ln["ingredient_id"] = str(ln["ingredient_id"]).upper()
        if ln.get("unit_cost") in (None, ""):
            ln["unit_cost"] = on_po[ln["ingredient_id"]]["unit_cost"]
    if not wanted:
        raise InventoryError("Enter at least one quantity that arrived.")
    now = now_fn()
    got = {ln["ingredient_id"]: qty(ln["qty"]) for ln in wanted}
    new_lines = [{**ln, "received_qty": qout(qty(ln.get("received_qty")) + got.get(ln["ingredient_id"], Decimal(0)))}
                 for ln in po["lines"]]
    complete = all(qty(ln["received_qty"]) >= qty(ln["qty"]) for ln in new_lines)
    status = RECEIVED if complete else PARTIAL
    saved = _save_po(db, po, {"status": status, "lines": new_lines},
                     {"status": status, "at": iso(now), "by": clean(by) or "staff", "note": "delivery booked"}, now,
                     [APPROVED, SENT, PARTIAL])                     # claims the order first: two people cannot book it twice
    try:
        delivery = receive_delivery(db, branch=po["branch_id"], lines=wanted, supplier_id=po["supplier_id"], po_no=po["_id"],
                                    note=note, by=by, now_fn=lambda: now)
    except Exception:
        db[POS].update_one({"_id": po["_id"]}, {"$set": {"status": po["status"], "lines": po["lines"]},
                                                "$inc": {"version": 1}, "$pop": {"history": 1}})
        raise
    db[POS].update_one({"_id": po["_id"]}, {"$push": {"deliveries": delivery["delivery_no"]}})
    activity.log(db, "po.received", by=by, branch_id=po["branch_id"], ref=po["_id"], now=now,
                 detail=f"{delivery['delivery_no']}, PKR {delivery['total_value']:,} ({PO_TEXT[status].lower()})")
    saved = db[POS].find_one({"_id": po["_id"]})
    return {"po": public_po(saved), "delivery": delivery}


def close_po(db, po_no, *, reason, by: str = "staff", now_fn=now_pkt) -> dict:
    """Cancel an order nothing has arrived for, or close a part-received one (the rest is not coming)."""
    po = _po(db, po_no)
    try:
        why = clean_reason(reason, "cancellation")
    except ValueError as exc:
        raise InventoryError(str(exc))
    if po["status"] in (DRAFT, APPROVED, SENT):
        new, allowed = CANCELLED, [DRAFT, APPROVED, SENT]
    elif po["status"] == PARTIAL:
        new, allowed = CLOSED, [PARTIAL]
    else:
        raise InventoryError(f"{po['_id']} is already {PO_TEXT[po['status']].lower()}.", 409)
    now = now_fn()
    saved = _save_po(db, po, {"status": new, "closed_reason": why},
                     {"status": new, "at": iso(now), "by": clean(by) or "staff", "note": why}, now, allowed)
    activity.log(db, f"po.{new.lower()}", by=by, branch_id=po["branch_id"], ref=po["_id"], now=now, detail=why)
    return public_po(saved)


def po_text(po: dict) -> str:
    """A plain-text purchase order to paste into WhatsApp or an email to the supplier."""
    width = 46
    lines = ["URBAN TANDOOR - PURCHASE ORDER".center(width), "=" * width,
             f"{po['po_no']}   {po['created_at'][:10]}", f"From : Urban Tandoor {po['branch_name']}",
             f"To   : {po['supplier_name']}", "-" * width]
    for ln in po["lines"]:
        lines.append(f"{ln['name'][:24]:<24} {qout(ln['qty']):>8} {ln['unit'] or '':<4} @ {ln['unit_cost']:>6}")
    lines += ["-" * width, f"{'Estimated total':<32} PKR {po['total']:>8,}"]
    if po.get("note"):
        lines.append(f"Note: {po['note']}")
    if po.get("approved_by"):
        lines.append(f"Approved by {po['approved_by']}")
    lines.append("Please confirm the delivery date. Thank you.")
    return "\n".join(lines)


# ---------------------------------------------------------------- stock counts (stock-take)
def _count(db, count_no: str) -> dict:
    count = db[COUNTS].find_one({"_id": str(count_no or "").strip().upper()})
    if count is None:
        raise InventoryError(f"No stock count {count_no}.", 404)
    return count


def public_count(count: dict, with_expected: bool = False, db=None) -> dict:
    """Blind by default: the people counting never see the expected amount. Managers ask with_expected=True."""
    view = {k: v for k, v in count.items() if k not in ("_id", "hold")}
    view["counted_lines"] = sum(ln.get("counted") is not None for ln in count["lines"])
    if with_expected and db is not None and count["status"] == COUNT_OPEN:
        view["review"] = review_count(db, count["_id"])
    return view


def open_count(db, branch_id: str) -> dict | None:
    count = db[COUNTS].find_one({"branch_id": branch_id, "status": COUNT_OPEN})
    return public_count(count) if count else None


def start_count(db, *, branch, category=None, by: str = "staff", now_fn=now_pkt) -> dict:
    b = _branch(db, branch)
    ings = _ingredients(db)
    rows = [r for r in db[STOCK].find({"branch_id": b["_id"]})
            if not category or ings.get(r["ingredient_id"], {}).get("category") == category]
    if not rows:
        raise InventoryError(f"No ingredients in category '{category}' at this branch.", 404)
    now = now_fn()
    hold = secrets.token_hex(8)
    try:
        db[COUNT_LOCKS].insert_one({"_id": b["_id"], "hold": hold, "at": iso(now)})
    except Exception:
        current = db[COUNTS].find_one({"branch_id": b["_id"], "status": COUNT_OPEN}, {"count_no": 1})
        raise InventoryError(f"A stock count is already open at {b['branch_name']}"
                             + (f" ({current['count_no']})" if current else "") + ". Finish or cancel it first.", 409)
    lines = sorted(({"ingredient_id": r["ingredient_id"], "name": ings.get(r["ingredient_id"], {}).get("ingredient_name"),
                     "category": ings.get(r["ingredient_id"], {}).get("category"),
                     "unit": ings.get(r["ingredient_id"], {}).get("unit"), "counted": None}
                    for r in rows), key=lambda ln: (ln["category"] or "", ln["name"] or ""))
    doc = {"branch_id": b["_id"], "branch_name": b["branch_name"], "category": category or None, "status": COUNT_OPEN,
           "lines": lines, "started_by": clean(by) or "staff", "started_at": iso(now), "version": 1, "hold": hold,
           "business_date": now.date().isoformat()}
    try:
        insert_numbered(db, COUNTS, doc, counter="stock_counts", prefix="COUNT", year=_year(now), number_field="count_no",
                        error_cls=lambda m: InventoryError(m, 503))
    except Exception:
        db[COUNT_LOCKS].delete_one({"_id": b["_id"], "hold": hold})
        raise
    db[COUNT_LOCKS].update_one({"_id": b["_id"]}, {"$set": {"count_no": doc["count_no"]}})
    activity.log(db, "inventory.count_started", by=by, branch_id=b["_id"], ref=doc["count_no"], now=now,
                 detail=f"{len(lines)} item(s)" + (f" in {category}" if category else ""))
    return public_count(doc)


def enter_counts(db, count_no, counts: dict, *, by: str = "staff", now_fn=now_pkt) -> dict:
    """{ingredient_id: counted quantity}. Can be called many times (several people, several shelves); the last number
    entered for an item wins. Leave an item out (or send None) to keep it uncounted."""
    count = _count(db, count_no)
    if count["status"] != COUNT_OPEN:
        raise InventoryError(f"{count['_id']} is already {count['status'].lower()}.", 409)
    known = {ln["ingredient_id"] for ln in count["lines"]}
    unknown = [k for k in counts if k not in known]
    if unknown:
        raise InventoryError(f"Not part of this count: {', '.join(unknown)}.")
    now = now_fn()
    lines = []
    for ln in count["lines"]:
        if ln["ingredient_id"] in counts and counts[ln["ingredient_id"]] not in ("", None):
            amount = qty(counts[ln["ingredient_id"]], f"Count of {ln['name']}")
            if amount < 0:
                raise InventoryError(f"The count of {ln['name']} cannot be negative.")
            ln = {**ln, "counted": qout(amount), "counted_by": clean(by) or "staff", "counted_at": iso(now)}
        lines.append(ln)
    result = db[COUNTS].find_one_and_update({"_id": count["_id"], "version": count["version"], "status": COUNT_OPEN},
                                            {"$set": {"lines": lines}, "$inc": {"version": 1}}, return_document=ReturnDocument.AFTER)
    if result is None:
        raise InventoryError("Someone else saved counts at the same moment. Your screen will reload; enter them again.", 409)
    return public_count(result)


def review_count(db, count_no) -> dict:
    """For the manager: counted vs. what the system expected, line by line, with the value of each difference."""
    count = _count(db, count_no)
    rows, total_value = [], money(0)
    stock = {r["ingredient_id"]: r for r in db[STOCK].find({"branch_id": count["branch_id"]})}
    for ln in count["lines"]:
        if ln.get("counted") is None:
            continue
        row = stock.get(ln["ingredient_id"], {})
        expected = qty(row.get("on_hand"))
        diff = qty(ln["counted"]) - expected
        value = money(row.get("unit_cost_pkr") or 0) * diff
        total_value += value
        rows.append({"ingredient_id": ln["ingredient_id"], "name": ln["name"], "unit": ln["unit"], "expected": qout(expected),
                     "counted": ln["counted"], "difference": qout(diff), "value": out(value)})
    rows.sort(key=lambda r: -abs(r["value"]))
    return {"count_no": count["_id"], "rows": rows, "counted": len(rows), "not_counted": len(count["lines"]) - len(rows),
            "differences": sum(r["difference"] != 0 for r in rows), "net_value": out(total_value),
            "loss_value": out(sum((money(r["value"]) for r in rows if r["value"] < 0), money(0)))}


def finish_count(db, count_no, *, approved_by=None, manager_code=None, by: str = "staff", now_fn=now_pkt) -> dict:
    """A manager approves; each counted item's stock is set to the counted amount (a COUNT_ADJUSTMENT movement for every
    difference). Items nobody counted are left as they are."""
    count = _count(db, count_no)
    if count["status"] != COUNT_OPEN:
        raise InventoryError(f"{count['_id']} is already {count['status'].lower()}.", 409)
    if not any(ln.get("counted") is not None for ln in count["lines"]):
        raise InventoryError("Nothing has been counted yet.")
    try:
        approver = staff_service.approver_name(db, approved_by, manager_code, "inventory.approve")
    except ApprovalError as exc:
        raise InventoryError(str(exc), 403)
    now = now_fn()
    claimed = db[COUNTS].find_one_and_update({"_id": count["_id"], "version": count["version"], "status": COUNT_OPEN},
                                             {"$set": {"status": "FINISHING"}, "$inc": {"version": 1}})
    if claimed is None:
        raise InventoryError("The count was changed just now. Open it again and retry.", 409)
    results = []
    for ln in count["lines"]:
        if ln.get("counted") is None:
            continue
        sid = _sid(count["branch_id"], ln["ingredient_id"])
        for _ in range(5):                                   # set on_hand to the count, even if an order completes meanwhile
            row = db[STOCK].find_one({"_id": sid})
            diff = qty(ln["counted"]) - qty(row.get("on_hand"))
            if diff == 0:
                results.append({"ingredient_id": ln["ingredient_id"], "name": ln["name"], "difference": 0, "value": 0})
                break
            d = float(diff)
            if db[STOCK].update_one({"_id": sid, "on_hand": row.get("on_hand")},
                                    {"$inc": {"on_hand": d, "available": d, "adjustment": d}}).modified_count:
                cost = money(row.get("unit_cost_pkr") or 0)
                move = {"movement_date": now.date().isoformat(), "branch_id": count["branch_id"],
                        "ingredient_id": ln["ingredient_id"], "movement_type": "COUNT_ADJUSTMENT", "qty_signed": qout(diff),
                        "unit": ln["unit"], "reference": count["_id"], "reason": "Stock count",
                        "data_type": "LIVE", "unit_cost_pkr": out(cost), "value_pkr": out(cost * diff), "by": clean(by),
                        "approved_by": approver, "created_at": iso(now), "updated_at": iso(now)}
                insert_numbered(db, MOVES, move, counter="stock_movements", prefix="MOV", year=_year(now),
                                number_field="movement_id", error_cls=lambda m: InventoryError(m, 503))
                refresh_row(db, sid)
                results.append({"ingredient_id": ln["ingredient_id"], "name": ln["name"], "difference": qout(diff),
                                "value": out(cost * diff)})
                break
    net = sum((money(r["value"]) for r in results), money(0))
    final = db[COUNTS].find_one_and_update({"_id": count["_id"]}, {"$set": {
        "status": COUNT_FINISHED, "finished_at": iso(now), "finished_by": clean(by) or "staff", "approved_by": approver,
        "results": results, "net_value": out(net)}}, return_document=ReturnDocument.AFTER)
    db[COUNT_LOCKS].delete_one({"_id": count["branch_id"]})
    activity.log(db, "inventory.count_finished", by=by, branch_id=count["branch_id"], ref=count["_id"], now=now,
                 detail=f"{sum(r['difference'] != 0 for r in results)} difference(s), net PKR {out(net):,}, "
                        f"approved by {approver}")
    return public_count(final)


def cancel_count(db, count_no, *, by: str = "staff", now_fn=now_pkt) -> dict:
    count = _count(db, count_no)
    if count["status"] != COUNT_OPEN:
        raise InventoryError(f"{count['_id']} is already {count['status'].lower()}.", 409)
    now = now_fn()
    final = db[COUNTS].find_one_and_update({"_id": count["_id"], "status": COUNT_OPEN},
                                           {"$set": {"status": COUNT_CANCELLED, "finished_at": iso(now),
                                                     "finished_by": clean(by) or "staff"}}, return_document=ReturnDocument.AFTER)
    if final is None:
        raise InventoryError("The count was changed just now. Open it again.", 409)
    db[COUNT_LOCKS].delete_one({"_id": count["branch_id"]})
    activity.log(db, "inventory.count_cancelled", by=by, branch_id=count["branch_id"], ref=count["_id"], now=now)
    return public_count(final)


def get_count(db, count_no, with_expected: bool = False) -> dict:
    return public_count(_count(db, count_no), with_expected, db)


def list_counts(db, branch_id: str, limit: int = 20) -> list:
    return [public_count(c) for c in db[COUNTS].find({"branch_id": branch_id}).sort("_id", -1).limit(limit)]
