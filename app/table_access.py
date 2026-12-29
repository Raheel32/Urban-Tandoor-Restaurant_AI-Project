"""
ORDERING AT THE TABLE: the QR code, the table PIN, "call the waiter" and "ask for the bill" (docs/QR_TABLES.md).

    QR code   a fixed secret link per table. It only says WHICH table it is; it may be photographed.
    PIN       4 digits the waiter tells the guests. Without it nobody can send an order to the table.
    visit     a random id that lives as long as the PIN. A chat that gave the right PIN keeps the visit, so the guests type the
              PIN once and can order more. New PIN = new visit = every phone of the earlier guests is out.

    guests scan ──► menu ──► PIN once ──► order, order more, call the waiter, ask for the bill
                                              all their orders have the same visit = one bill
    the last open bill of the visit is paid (or staff press "New PIN" / "Clear table") ──► new PIN, new visit

The PIN is asked wherever a customer orders dine-in (app, chat, WhatsApp): the check is in orders.prepare_order. Orders that
staff enter need no PIN. PINs are kept readable, because the waiter must read them out; they are worth nothing after the visit.
"""
import logging
import re
import secrets
from datetime import datetime, timedelta

from pymongo import ReturnDocument

from chatbot.clock import now_pkt

from . import activity
from .common import iso

log = logging.getLogger(__name__)
ACCESS, REQUESTS = "table_access", "table_requests"
KINDS = {"waiter": "Call the waiter", "bill": "Bring the bill", "paid": "Paid with the QR code"}
MAX_WRONG, WRONG_MINUTES = 20, 60                 # wrong PINs per table before the table must wait for staff
CODE_RE = re.compile(r"^[A-Za-z0-9_-]{8,40}$")
NEED_PIN = "Please give the 4-digit PIN of the table. The waiter tells it to the guests who sit there."


class TableError(Exception):
    def __init__(self, text: str, status: int = 422):
        super().__init__(text)
        self.status = status


# ---------------------------------------------------------------- the PIN of a table
def _new_pin(old: str | None = None) -> str:
    while True:
        pin = f"{secrets.randbelow(10_000):04d}"
        if pin != old and len(set(pin)) > 1:                       # not 0000, 1111 ... and never the same again
            return pin


def _fresh(now, old_pin: str | None = None) -> dict:
    return {"pin": _new_pin(old_pin), "visit": secrets.token_hex(8), "since": iso(now), "wrong": 0, "wrong_since": None}


def _table(db, branch_id: str, table_no) -> dict:
    table = db["tables"].find_one({"branch_id": branch_id, "table_no": table_no})
    if table is None or not table.get("active", True):
        raise TableError("This table is not in use. Please ask the staff.", 404)
    return table


def get(db, branch_id: str, table_no: int, now_fn=now_pkt) -> dict:
    """The QR code and PIN of a table. Made the first time they are needed."""
    table = _table(db, branch_id, table_no)
    found = db[ACCESS].find_one({"_id": table["_id"]})
    return found or db[ACCESS].find_one_and_update(
        {"_id": table["_id"]}, {"$setOnInsert": {"branch_id": branch_id, "table_no": table_no,
                                                 "code": secrets.token_urlsafe(9), **_fresh(now_fn())}},
        upsert=True, return_document=ReturnDocument.AFTER)


def all_for(db, branch_id: str, now_fn=now_pkt) -> dict:
    """{table number: QR code and PIN} for every table in use."""
    known = {a["table_no"]: a for a in db[ACCESS].find({"branch_id": branch_id})}
    nos = [t["table_no"] for t in db["tables"].find({"branch_id": branch_id, "active": {"$ne": False}}, {"table_no": 1})]
    return {no: known.get(no) or get(db, branch_id, no, now_fn) for no in nos}


def by_code(db, code) -> dict:
    found = db[ACCESS].find_one({"code": code}) if CODE_RE.match(str(code or "")) else None
    if found is None:
        raise TableError("This QR code is not known. Please ask the staff.", 404)
    _table(db, found["branch_id"], found["table_no"])
    return found


def check_pin(db, branch_id: str, table_no: int, pin, now_fn=now_pkt) -> dict:
    """The right PIN gives the table's access (with its visit). Wrong ones are counted per table, so nobody can try them all."""
    access, now = get(db, branch_id, table_no, now_fn), now_fn()
    start = access.get("wrong_since")
    counting = bool(start) and now - datetime.fromisoformat(start) < timedelta(minutes=WRONG_MINUTES)
    if counting and access.get("wrong", 0) >= MAX_WRONG:
        raise TableError(f"Too many wrong PINs for table {table_no}. Please ask the waiter for a new PIN.", 429)
    if secrets.compare_digest(re.sub(r"\D", "", str(pin or "")).encode(), access["pin"].encode()):
        return access
    change = {"$inc": {"wrong": 1}} if counting else {"$set": {"wrong": 1, "wrong_since": iso(now)}}
    after = db[ACCESS].find_one_and_update({"_id": access["_id"]}, change, return_document=ReturnDocument.AFTER)
    if after["wrong"] == MAX_WRONG:
        activity.log(db, "table.pin_blocked", by="customer", branch_id=branch_id, ref=access["_id"], now=now,
                     detail=f"Table {table_no}: {MAX_WRONG} wrong PINs")
    raise TableError("That table PIN is not right. Please ask the waiter for the PIN of your table.", 403)


def valid(db, branch_id: str, table_no: int, visit) -> bool:
    return bool(visit) and db[ACCESS].find_one({"branch_id": branch_id, "table_no": table_no, "visit": str(visit)},
                                               {"_id": 1}) is not None


def new_pin(db, branch_id: str, table_no: int, *, by: str = "staff", why: str = "", now_fn=now_pkt) -> dict:
    """The guests left: a new PIN, a new visit, and their open requests are gone."""
    access, now = get(db, branch_id, table_no, now_fn), now_fn()
    saved = db[ACCESS].find_one_and_update({"_id": access["_id"]}, {"$set": _fresh(now, access["pin"])},
                                           return_document=ReturnDocument.AFTER)
    db[REQUESTS].delete_many({"table_id": access["_id"]})
    activity.log(db, "table.new_pin", by=by, branch_id=branch_id, ref=access["_id"], now=now,
                 detail=f"Table {table_no}" + (f": {why}" if why else ""))        # never the PIN itself
    return saved


# ---------------------------------------------------------------- the orders of a visit
def orders_of(db, visit: str) -> list:
    from .orders import CANCELLED, ORDERS, REJECTED
    return [o for o in db[ORDERS].find({"table_visit": visit}).sort("_id", 1) if o["status"] not in (REJECTED, CANCELLED)]


def _unpaid(order: dict) -> bool:
    return (order.get("payment") or {}).get("status") != "paid"


def unpaid_tables(db, branch_id: str, extra: dict | None = None) -> set:
    """Table numbers whose guests still have something to pay: they are still sitting there. `extra` = a filter on the orders."""
    from .orders import CANCELLED, ORDERS, REJECTED
    visits = {a["visit"]: a["table_no"] for a in db[ACCESS].find({"branch_id": branch_id}, {"visit": 1, "table_no": 1})}
    rows = db[ORDERS].find({"table_visit": {"$in": list(visits)}, "status": {"$nin": [REJECTED, CANCELLED]},
                            "payment.status": {"$ne": "paid"}, **(extra or {})}, {"table_visit": 1})
    return {visits[o["table_visit"]] for o in rows}


def after_payment(db, bill: dict, *, by: str = "staff", now_fn=now_pkt) -> None:
    """A bill was paid in full: a table whose orders are now all paid gets a new PIN. Friends at the same table may pay
    separately: the PIN stays until the last of them has paid. Never fails the payment."""
    from .orders import ORDERS
    try:
        visits = {o["table_visit"]: o for o in db[ORDERS].find({"_id": {"$in": bill["order_nos"]}, "table_visit": {"$exists": True}})}
        for visit, order in visits.items():
            if valid(db, order["branch_id"], order["table_no"], visit) and not any(_unpaid(o) for o in orders_of(db, visit)):
                new_pin(db, order["branch_id"], order["table_no"], by=by, why=f"{bill['bill_no']} paid", now_fn=now_fn)
    except Exception:
        log.exception("Could not renew the table PIN after %s", bill.get("bill_no"))


def to_pay(db, visit: str, now_fn=now_pkt) -> list:
    """The table's open bills with their Raast code (docs/RAAST.md). Only once staff made the bill: before that a discount or
    tax can still change the amount."""
    from . import bills, raast                             # here, not at the top: bills uses this module
    numbers = sorted({o["bill_no"] for o in orders_of(db, visit) if o.get("bill_no")})
    found = [(b, raast.for_bill(db, b, now_fn)) for b in (bills.get_bill(db, n) for n in numbers)]
    return [{"bill_no": b["bill_no"], **code} for b, code in found if code]


# ---------------------------------------------------------------- "call the waiter", "ask for the bill"
def ask(db, access: dict, kind: str, now_fn=now_pkt) -> None:
    if kind not in KINDS:
        raise TableError("Unknown request.")
    if kind == "bill" and not any(_unpaid(o) for o in orders_of(db, access["visit"])):
        raise TableError("There is nothing to pay at this table yet.", 409)
    if kind == "paid" and not to_pay(db, access["visit"], now_fn):
        raise TableError("There is no bill to pay at this table.", 409)
    db[REQUESTS].update_one({"_id": f"{access['_id']}:{kind}"},                 # one of each per table; asking again changes nothing
                            {"$setOnInsert": {"branch_id": access["branch_id"], "table_id": access["_id"], "kind": kind,
                                              "table_no": access["table_no"], "at": iso(now_fn())}}, upsert=True)


def open_requests(db, branch_id: str) -> list:
    return list(db[REQUESTS].find({"branch_id": branch_id}).sort("at", 1))


def done(db, branch_id: str, request_id, *, by: str = "staff", now_fn=now_pkt) -> dict:
    found = db[REQUESTS].find_one_and_delete({"_id": str(request_id or ""), "branch_id": branch_id})
    if found is None:
        raise TableError("Somebody already took care of this.", 409)
    activity.log(db, "table.request_done", by=by, branch_id=branch_id, ref=found["table_id"], now=now_fn(),
                 detail=f"Table {found['table_no']}: {KINDS[found['kind']].lower()}, asked at {found['at'][11:16]}")
    return found


# ---------------------------------------------------------------- what the guests see
def _room(db, table: dict) -> str | None:
    """What this room costs, shown before anybody orders (app/rooms.py)."""
    from . import rooms
    room = rooms.for_table(db, table["branch_id"], table["table_no"])
    return rooms.text(room) if room else None


def guest_view(db, table: dict | None) -> dict | None:
    """`table` = what the chat remembers: {"branch_id", "table_no", "visit"?}. Before the PIN only the table's name is shown;
    after it, everything ordered at the table (also from the other phones), without names."""
    if not table:
        return None
    try:
        doc = _table(db, table["branch_id"], table["table_no"])
    except TableError:
        return None
    branch = db["branches"].find_one({"_id": table["branch_id"]}, {"branch_name": 1}) or {}
    view = {"table_no": table["table_no"], "label": doc.get("label") or f"Table {table['table_no']}",
            "branch": {"id": table["branch_id"], "name": branch.get("branch_name")},
            "verified": valid(db, table["branch_id"], table["table_no"], table.get("visit")),
            "ended": False, "room": _room(db, table), "orders": [], "total_pkr": 0, "asked": [], "pay": []}
    if not view["verified"]:
        view["ended"] = bool(table.get("visit"))                   # they had the right PIN; it was renewed since (bill paid)
        return view
    from .orders import size_suffix, status_label
    orders = orders_of(db, table["visit"])
    view["orders"] = [{"no": o["order_no"], "status_text": status_label(o), "total_pkr": o["total_pkr"], "paid": not _unpaid(o),
                       "items": [f"{ln['qty']} × {ln['item_name']}{size_suffix(ln.get('size'))}" for ln in o["lines"]]}
                      for o in orders]
    view["total_pkr"] = sum(o["total_pkr"] for o in orders if _unpaid(o))
    view["pay"] = to_pay(db, table["visit"])
    view["asked"] = [r["kind"] for r in db[REQUESTS].find({"table_id": doc["_id"]}, {"kind": 1})]
    return view
