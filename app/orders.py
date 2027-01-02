"""
ORDERS - every rule about real orders, in ONE place.

Shared by the API (/orders), the chatbot (review_order / place_order tools) and the staff app, so the three can never
disagree about what an order is allowed to be.

    cart / item list ──► prepare_order ──► create_order ──► PENDING ──accept──► CONFIRMED ──► READY ──► COMPLETED
                         (check only)      reserve stock       │                (kitchen)       │
                                           order number        ├─reject──► REJECTED            └─► OUT_FOR_DELIVERY ─► COMPLETED
                                                               └─cancel──► CANCELLED                (delivery only)

Design decisions (see docs/ORDERS.md for the long version):
  * Prices, sizes, add-ons and stock are checked again HERE, through the same Cart rules the chatbot uses. Nothing the caller
    sends is trusted except ids and quantities.
  * Stock is RESERVED when the order is placed (service rule RULE007), released if it is rejected or cancelled, and
    CONSUMED (written to stock_movements) when it is completed. Each reservation is a conditional update
    ("only if enough is available"), so two customers can never both take the last portion.
  * Order numbers come from an atomic counter (ORD-2026-000001). If the counter is ever reset while old orders still exist,
    the clash is detected and the counter repairs itself instead of reusing a number.
  * A client_key makes placing an order idempotent: pressing "confirm" twice returns the same order, not two orders.
  * Status changes are conditional on the status the caller saw, so two staff members clicking at once cannot both win.
"""
import logging
import re
from datetime import datetime, timedelta
from decimal import Decimal

from pymongo.errors import DuplicateKeyError

from chatbot.cart import Cart, CartError, pkr
from chatbot.catalog import Catalog
from chatbot.clock import now_pkt
from . import abuse
from . import table_access
from . import activity
from . import config
from . import delivery
from . import foodpanda
from . import push
from . import hours
from . import rooms
from .common import iso
from .inventory import refresh_row
from .numbering import insert_numbered

log = logging.getLogger(__name__)

ORDERS = "orders"

# ------------------------------------------------------------------ vocabulary
ORDER_TYPE_LABELS = {"pickup": "Pickup", "dine_in": "Dine-in", "delivery": "Delivery"}

PENDING, CONFIRMED, READY = "PENDING", "CONFIRMED", "READY"
OUT_FOR_DELIVERY, COMPLETED = "OUT_FOR_DELIVERY", "COMPLETED"
REJECTED, CANCELLED = "REJECTED", "CANCELLED"
STATUSES = (PENDING, CONFIRMED, READY, OUT_FOR_DELIVERY, COMPLETED, REJECTED, CANCELLED)
OPEN_STATUSES = (PENDING, CONFIRMED, READY, OUT_FOR_DELIVERY)

TRANSITIONS = {
    PENDING: {CONFIRMED, REJECTED, CANCELLED},
    CONFIRMED: {READY, CANCELLED},
    READY: {OUT_FOR_DELIVERY, COMPLETED, CONFIRMED, CANCELLED},      # READY -> CONFIRMED is the kitchen's "undo"
    OUT_FOR_DELIVERY: {COMPLETED, CANCELLED},                        # CANCELLED: nobody took the food at the door
}
NEEDS_REASON = {REJECTED, CANCELLED}
WALK_IN = "Walk-in guest"                             # the name of a takeaway guest who gave none (staff orders)

PAYMENT_TEXT = {"pickup": "Pay at the counter", "dine_in": "Pay at the table",
                "delivery": "Cash on delivery"}
# how the customer will pay (the chat asks; PAYMENT_CHOICES in .env says which ones are offered)
PAYMENT_LABELS = {
    "pickup": {"cash": "Pay at the counter", "card": "Pay by card at the counter",
               "online": "Online transfer before pickup"},
    "delivery": {"cash": "Cash on delivery", "card": "Card on delivery (the rider brings a card machine)",
                 "online": "Online transfer before the food is sent"},
    "dine_in": {"cash": "Pay at the table", "card": "Pay at the table", "online": "Pay at the table"},
}
PAYMENT_WORDS = {"cash": "cash", "cod": "cash", "cash on delivery": "cash", "card": "card", "credit card": "card",
                 "debit card": "card", "card machine": "card", "online": "online", "transfer": "online",
                 "online transfer": "online", "bank": "online", "bank transfer": "online", "jazzcash": "online",
                 "easypaisa": "online", "raast": "online"}
NO_ANSWER = {"", "no", "none", "nothing", "no landmark", "n/a", "na", "-", "nahi", "koi nahi"}
CHARGES_NOT_INCLUDED = "Taxes and bank discounts are not configured yet, so they are not included."

PHONE_RE = re.compile(r"^(?:\+?92|0)(3\d{9})$")          # Pakistani mobile: 03XXXXXXXXX / +923XXXXXXXXX / 923XXXXXXXXX


class OrderError(Exception):
    """A rule was broken. The message is written to be shown to a customer or a staff member as it is."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status                                # HTTP status the API should answer with


# ------------------------------------------------------------------ small helpers
def normalize_phone(raw) -> str | None:
    """'0300-1234567' / '+92 300 1234567' -> '+923001234567'. None if it is not a Pakistani mobile number."""
    digits = re.sub(r"[\s\-()]", "", str(raw or ""))
    m = PHONE_RE.match(digits)
    return f"+92{m[1]}" if m else None


def mask_phone(phone: str | None) -> str | None:
    """'+923001234567' -> '+92 3** *** 4567' (enough for the customer to recognise it, not enough to leak it)."""
    if not phone:
        return None
    return f"{phone[:3]} {phone[3]}** *** {phone[-4:]}"


def status_label(order: dict) -> str:
    s, kind = order.get("status"), order.get("order_type")
    if s == READY:
        return {"pickup": "Ready for pickup", "dine_in": "Ready to serve", "delivery": "Ready, waiting for the rider"}.get(kind, "Ready")
    return {PENDING: "Waiting for the restaurant to accept", CONFIRMED: "Accepted, being prepared",
            OUT_FOR_DELIVERY: "Out for delivery", COMPLETED: "Completed",
            REJECTED: "Declined by the restaurant", CANCELLED: "Cancelled"}.get(s, s or "?")


def size_suffix(size: str | None) -> str:
    """' (Large)' for a real size choice; nothing for the standard one ('Regular', 'Regular / Standard') or a deal."""
    return "" if not size or str(size).lower().startswith("regular") or size == "Deal" else f" ({size})"


def deal_contents(line: dict) -> str:
    """' (2 x Chicken Biryani, 2 x Soft Drink Can)' for a deal line, per ONE deal; nothing for a dish."""
    parts = [f"{p['qty']} x {p['item_name']}" for p in line.get("parts") or []]
    return f" ({', '.join(parts)})" if parts else ""


def minutes_since(iso_text: str | None, now: datetime) -> int | None:
    if not iso_text:
        return None
    try:
        return max(0, int((now - datetime.fromisoformat(iso_text)).total_seconds() // 60))
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ checking an order (no writes)
def payment_choice(order_type: str, choice) -> str:
    """'JazzCash' / 'card' / None -> 'online' / 'card' / 'cash'. Refuses a way of paying the restaurant does not offer."""
    word = " ".join(str(choice or "").lower().split())
    found = PAYMENT_WORDS.get(word, "cash" if not word else None)
    if found is None:
        raise OrderError(f"Unknown payment choice '{choice}'. Choose one of: {', '.join(config.PAYMENT_CHOICES)}.")
    if order_type != "dine_in" and found not in config.PAYMENT_CHOICES:
        raise OrderError(f"{found.capitalize()} payment is not available. Choose one of: {', '.join(config.PAYMENT_CHOICES)}.")
    return found


def _parse_pickup(text, now: datetime) -> datetime | None:
    """'asap' / None -> None (as soon as it is ready). '19:30', '7:30 pm', '7pm' -> that time today (or just after midnight,
    within ORDER_PICKUP_MAX_HOURS). Too soon or too far ahead is refused."""
    raw = " ".join(str(text or "").lower().replace(".", ":").split())
    if raw in ("", "asap", "now", "as soon as possible", "jaldi", "abhi", "when ready"):
        return None
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", raw) or re.search(r"t(\d{2}):(\d{2})", raw)
    if not m:
        raise OrderError("Please give the pickup time like 19:30 or 7:30 pm, or say 'as soon as possible'.")
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    ampm = m.group(3) if m.re.groups >= 3 else None
    if ampm == "pm" and hour < 12:
        hour += 12
    if ampm == "am" and hour == 12:
        hour = 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise OrderError("That pickup time does not look right. Please give it like 19:30 or 7:30 pm.")
    when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if when < now - timedelta(minutes=1):
        when += timedelta(days=1)
    if when < now + timedelta(minutes=config.ORDER_PICKUP_MIN_LEAD_MINUTES):
        raise OrderError(f"Pickup needs at least {config.ORDER_PICKUP_MIN_LEAD_MINUTES} minutes. Choose a later time or "
                         "'as soon as possible'.")
    if when > now + timedelta(hours=config.ORDER_PICKUP_MAX_HOURS):
        raise OrderError(f"Pickup can be planned up to {config.ORDER_PICKUP_MAX_HOURS} hours ahead. For later, call the "
                         "restaurant.")
    return when


def _check_details(order_type: str, customer_name, phone, address, table_no, note, branch: dict, walk_in: bool = False) -> dict:
    name = " ".join(str(customer_name or "").split()) or (WALK_IN if walk_in else "")
    if not (2 <= len(name) <= 60) or not re.search(r"[^\W\d_]", name):
        raise OrderError("Please give the customer's name (2 to 60 characters).")
    clean_phone = normalize_phone(phone) if phone else None
    if phone and clean_phone is None:
        raise OrderError("That phone number does not look right. Please give a Pakistani mobile number such as 0300 1234567.")
    if order_type in ("pickup", "delivery") and clean_phone is None and not (walk_in and order_type == "pickup"):
        raise OrderError(f"A mobile number is needed for {ORDER_TYPE_LABELS[order_type].lower()} orders, "
                         "so the restaurant can call about the order.")
    out: dict = {"customer": {"name": name, "phone": clean_phone}}

    if order_type == "delivery":
        addr = " ".join(str(address or "").split())
        if not (10 <= len(addr) <= 250):
            raise OrderError("Please give the full delivery address (house/flat, street, block and area).")
        out["delivery"] = {"address": addr}
    if order_type == "dine_in":
        try:
            table = int(table_no)
            if table != float(table_no):
                raise ValueError
        except (TypeError, ValueError):
            raise OrderError("Please give the table number for a dine-in order.")
        limit = int(branch.get("tables") or 200)
        if not 1 <= table <= limit:
            raise OrderError(f"{branch['branch_name']} has tables 1 to {limit}. Please check the table number.")
        out["table_no"] = table
    out["note"] = " ".join(str(note or "").split())[:200] or None
    return out


def _check_table_in_use(db, branch: dict, table_no: int) -> None:
    """Once the branch has real tables (app/reservations.py), the table must exist and be in use."""
    if not db["tables"].find_one({"branch_id": branch["_id"]}, {"_id": 1}):
        return                                            # no tables set up yet: the 1..N check above is enough
    table = db["tables"].find_one({"branch_id": branch["_id"], "table_no": table_no})
    if table is None or not table.get("active", True):
        raise OrderError(f"Table {table_no} is not in use at {branch['branch_name']}. Please check the table number.")


def _build_cart(db, branch: str, items: list, now_fn) -> tuple:
    """Rebuild the order through the normal cart rules (branch, orderable dish, approved size, add-ons, LIVE stock)."""
    if not items:
        raise OrderError("The order has no items. Add something to the cart first.")
    if len(items) > 30:
        raise OrderError("An order can have at most 30 lines.")
    cart = Cart(Catalog(db), now_fn)
    warnings: list = []
    try:
        cart.set_branch(branch)
        for it in items:
            if not isinstance(it, dict) or not (it.get("menu_id") or it.get("deal_id")):
                raise OrderError("Every order line needs a menu_id (or a deal_id).")
            qty = it.get("quantity", it.get("qty", 1))
            if it.get("deal_id"):                           # a deal (app/deals.py): one line holding its parts
                _, warn = cart.add_deal(it["deal_id"], qty, it.get("choices"), it.get("notes"))
            else:
                _, warn = cart.add_item(it["menu_id"], qty, it.get("variant_id"), it.get("addon_ids"), it.get("notes"))
            warnings += warn
    except CartError as exc:
        raise OrderError(str(exc), 409 if "stock" in str(exc).lower() else 422) from exc
    return cart, list(dict.fromkeys(warnings))


def _extras(order_type: str, landmark, delivery_instructions, payment, pickup_time, now: datetime) -> dict:
    """The extra details the chat collects: landmark and rider instructions (delivery), pickup time (pickup), payment."""
    out: dict = {}
    if order_type == "delivery":
        mark = " ".join(str(landmark or "").split())[:120]
        steps = " ".join(str(delivery_instructions or "").split())[:200]
        out["delivery_extra"] = {"landmark": None if mark.lower() in NO_ANSWER else mark,
                                 "instructions": None if steps.lower() in NO_ANSWER else steps}
    if order_type == "pickup":
        when = _parse_pickup(pickup_time, now)
        out["pickup_at"] = when.isoformat(timespec="minutes") if when else None
    choice = payment_choice(order_type, payment)
    out["payment"] = {"status": "unpaid", "method": PAYMENT_LABELS[order_type][choice], "choice": choice}
    if choice == "online" and order_type != "dine_in":
        out["payment"]["transfer"] = {"received_by": None, "received_at": None}
    return out


def prepare_order(db, *, branch: str, order_type: str, customer_name=None, phone=None, address=None, table_no=None,
                  note=None, items: list, landmark=None, delivery_instructions=None, payment=None, pickup_time=None,
                  area=None, account: str | None = None, points: int | bool | None = None, promo_code: str | None = None, for_customer: bool = False,
                  table_visit: str | None = None, walk_in: bool = False, foodpanda_no: str | None = None, now_fn=now_pkt) -> dict:
    """Check everything and price the order, WITHOUT writing anything. Used for the review step and by create_order.
    `area` = the delivery area the customer picked (app/delivery.py); without it the area is read from the address.
    account + points = loyalty points of this phone (app/loyalty.py): True = as many as can be used, a number = exactly that
    many (what the customer saw in the summary; refused when it is no longer possible).
    table_visit = proof that the customer gave the PIN of the table (app/table_access.py); needed for_customer + dine_in.
    walk_in = takeaway for a guest at the counter (only staff): no name or phone number is needed.
    foodpanda_no = the number of an order staff copy from the Foodpanda tablet (app/foodpanda.py); goes with walk_in.
    for_customer = the chat or the app: the branch must be open and taking orders (app/hours.py). Staff are not stopped."""
    if order_type not in ORDER_TYPE_LABELS:
        raise OrderError(f"Order type must be one of: {', '.join(ORDER_TYPE_LABELS)}.")
    if order_type not in config.ORDER_TYPES:
        raise OrderError(f"{ORDER_TYPE_LABELS[order_type]} orders are not available right now.")
    cart, warnings = _build_cart(db, branch, items, now_fn)
    branch_doc = cart.catalog.branch(cart.branch_id)
    if (branch_doc.get("status") or "Active") != "Active":
        raise OrderError(f"{branch_doc['branch_name']} is not taking orders right now.")
    if for_customer:
        try:
            hours.check_customer_order(db, branch_doc["_id"], branch_doc["branch_name"], now_fn=now_fn)
        except hours.HoursError as exc:
            raise OrderError(str(exc), exc.status) from exc
    walk_in = walk_in and order_type == "pickup" and not for_customer
    details = _check_details(order_type, customer_name, phone, address, table_no, note, branch_doc, walk_in)
    if walk_in:
        details["walk_in"] = True
    extras = _extras(order_type, landmark, delivery_instructions, payment, pickup_time, now_fn())
    if walk_in and foodpanda_no is not None:
        ref = foodpanda.clean_ref(foodpanda_no)
        if not ref:
            raise OrderError("Type the order number from the Foodpanda tablet (3 to 24 letters and numbers).")
        twin = foodpanda.same_order(db, branch_doc["_id"], ref, now_fn().date().isoformat())
        if twin:
            raise OrderError(f"Foodpanda order {ref} was already entered today: {twin['_id']}.", 409)
        details.update(partner={"id": foodpanda.ID, "ref": ref}, customer={"name": f"Foodpanda {ref}", "phone": None})
        extras["payment"] = {"status": "unpaid", "method": "Foodpanda pays later", "choice": foodpanda.ID}
    if details.get("delivery"):
        details["delivery"].update(extras.pop("delivery_extra"))
    if for_customer and extras.get("pickup_at"):
        _check_pickup_open(db, branch_doc, datetime.fromisoformat(extras["pickup_at"]), now_fn)
    if order_type == "dine_in":
        _check_table_in_use(db, branch_doc, details["table_no"])
        if for_customer and not table_access.valid(db, branch_doc["_id"], details["table_no"], table_visit):
            raise OrderError(table_access.NEED_PIN, 403)

    subtotal = cart.subtotal()
    fee, notes, delivery_minutes = None, [CHARGES_NOT_INCLUDED], None
    room = rooms.for_table(db, branch_doc["_id"], details["table_no"]) if order_type == "dine_in" else None
    if room:                                              # kept with the order: the guest pays what they were told now
        details["room"] = room
        notes.insert(0, rooms.text(room))
    if order_type == "delivery" and delivery.has_zones(db, cart.branch_id):     # this branch uses delivery areas
        zone = _delivery_zone(db, area, details["delivery"], branch_doc, subtotal)
        fee, delivery_minutes = Decimal(str(zone["fee_pkr"])), zone.get("eta_minutes")
        details["delivery"].update({"area": zone["area"], "zone_id": zone["zone_id"]})
        if zone["free"]:
            notes.append(f"Free delivery (orders of PKR {zone['free_above_pkr']:,} or more).")
        elif zone.get("free_above_pkr") is not None:
            notes.append(f"Add PKR {zone['short_for_free_pkr']:,} more for free delivery.")
    elif order_type == "delivery":
        minimum = config.MIN_DELIVERY_ORDER_PKR
        if minimum is not None and subtotal < Decimal(str(minimum)):
            raise OrderError(f"Delivery needs a minimum order of PKR {pkr(minimum)}; this order is PKR {pkr(subtotal)}.")
        if config.DELIVERY_FEE_PKR is not None:
            fee = Decimal(str(config.DELIVERY_FEE_PKR))
        else:
            notes.append("The delivery charge is not set up yet: the restaurant will confirm it when they call.")

    promo = None
    if promo_code and not foodpanda_no:
        from . import promos                               # here, not at the top: promos uses bills
        try:
            promo = promos.check(db, promo_code, branch_id=branch_doc["_id"], order_type=order_type, subtotal=subtotal,
                                 phone=details["customer"].get("phone"), now=now_fn())
        except promos.PromoError as exc:
            raise OrderError(str(exc), exc.status) from exc
    off = Decimal(str(promo["amount"])) if promo else Decimal(0)
    used = _points(db, account, points, subtotal - off) if points else 0
    dishes = [p["menu_id"] for ln in cart.lines if ln.deal for p in ln.deal["parts"]]     # what is inside the deals
    prep = [(cart.catalog.get(m) or {}).get("prep_time_min") for m in [ln.menu_id for ln in cart.lines if not ln.deal] + dishes]
    prep = [p for p in prep if p]
    lines = []
    for ln in cart.lines:
        line = {"line_id": ln.line_id, "menu_id": ln.menu_id, "item_name": ln.item_name, "variant_id": ln.variant_id,
                "size": ln.variant_name, "qty": ln.qty, "unit_price_pkr": pkr(ln.unit_total),
                "line_total_pkr": pkr(ln.line_total), "notes": ln.notes,
                "add_ons": [{"addon_id": a["addon_id"], "name": a["name"], "price_pkr": pkr(a["price"] or 0)} for a in ln.addons]}
        if ln.deal:                                         # what is inside, for the kitchen, the bill and the receipt
            line.update({"deal_id": ln.deal["deal_id"], "choices": ln.deal["choices"], "variant_id": None,
                         "parts": [{k: p.get(k) for k in ("menu_id", "variant_id", "item_name", "qty")}
                                   for p in ln.deal["parts"]]})
        lines.append(line)
    return {
        "branch_id": cart.branch_id, "branch_name": branch_doc["branch_name"], "order_type": order_type, **details,
        "lines": lines, "items_count": sum(ln.qty for ln in cart.lines),
        "subtotal_pkr": pkr(subtotal), "delivery_fee_pkr": pkr(fee) if fee is not None else None,
        "total_pkr": pkr(subtotal + (fee or 0) - off - used), "charges_note": notes,
        **({"promo": promo} if promo else {}),
        **({"points": {"phone": account, "used": used}} if used else {}),
        "estimated_minutes": max(prep) if prep else None, "delivery_minutes": delivery_minutes, "warnings": warnings,
        "pickup_at": extras.get("pickup_at"), "payment": extras["payment"],
        "_needs": cart.ingredient_totals(),
    }


def _points(db, account: str | None, points, subtotal) -> int:
    from . import loyalty                                # here, not at the top: loyalty uses orders
    most = loyalty.usable(db, account, subtotal)
    if points is True:
        return most
    if int(points) > most:
        raise OrderError("Your points balance has changed. Please check the order again.", 409)
    return int(points)


def _check_pickup_open(db, branch_doc: dict, when: datetime, now_fn) -> None:
    """A pickup 'later today' must be at a time the branch is still open."""
    if hours.status(db, branch_doc["_id"], at=when, now_fn=now_fn)["open"]:
        return
    closes = hours.status(db, branch_doc["_id"], now_fn=now_fn).get("closes_at")
    when_closes = f" closes at {hours.clock_text(datetime.fromisoformat(closes))}" if closes else " is closed then"
    raise OrderError(f"{branch_doc['branch_name']}{when_closes}: please choose a pickup time while it is open, or "
                     "'as soon as possible'.")


def _delivery_zone(db, area, place: dict, branch_doc: dict, subtotal) -> dict:
    """The delivery area of this order (app/delivery.py), checked: it must be one of THIS branch's areas, switched on, and
    the order must reach the area's minimum."""
    try:
        zone = delivery.quote(db, area=area, address=place.get("address"), landmark=place.get("landmark"),
                              branch_id=branch_doc["_id"], subtotal=subtotal)
    except delivery.DeliveryError as exc:
        raise OrderError(str(exc), exc.status) from exc
    if zone["branch_id"] != branch_doc["_id"]:
        raise OrderError(f"{zone['area']} is delivered from our {zone['branch_name']} branch, not {branch_doc['branch_name']}. "
                         f"Move the order to {zone['branch_name']} (the cart is checked again there), or choose pickup.", 409)
    if zone["short_for_min_pkr"]:
        raise OrderError(f"Delivery to {zone['area']} needs a minimum order of PKR {zone['min_order_pkr']:,}; this order "
                         f"is PKR {pkr(subtotal):,}. Add PKR {zone['short_for_min_pkr']:,} more, or choose pickup.")
    return zone


# ------------------------------------------------------------------ stock
def _stock_id(branch_id: str, ingredient_id: str) -> str:
    return f"{branch_id}:{ingredient_id}"


def _release(db, branch_id: str, reserved: list) -> None:
    for r in reserved:
        db["branch_stock"].update_one({"_id": _stock_id(branch_id, r["ingredient_id"])},
                                      {"$inc": {"available": r["qty"], "reserved": -r["qty"]}})


def _reserve(db, branch_id: str, needs: dict) -> list:
    """Take the ingredients out of `available` and into `reserved`, one conditional update each. All or nothing."""
    done: list = []
    for ingredient_id, qty in sorted(needs.items()):
        q = round(float(qty), 4)
        if q <= 0:
            continue
        result = db["branch_stock"].update_one(
            {"_id": _stock_id(branch_id, ingredient_id), "available": {"$gte": q}},       # only if enough is left
            {"$inc": {"available": -q, "reserved": q}})
        if result.matched_count != 1:
            _release(db, branch_id, done)                                                  # undo what was taken so far
            raise OrderError("Sorry, some ingredients ran out while the order was being placed. "
                             "Please check the cart again.", 409)
        done.append({"ingredient_id": ingredient_id, "qty": q})
    return done


def _consume(db, order: dict, now: datetime, wasted_by: str | None = None) -> None:
    """The order was completed: the reserved ingredients were really used. Record it like any other stock movement.
    wasted_by: it was cancelled after cooking, so the ingredients are gone but nobody paid: recorded as wastage."""
    units = {i["_id"]: i.get("unit") for i in db["ingredients"].find(
        {"_id": {"$in": [r["ingredient_id"] for r in order.get("reserved_stock", [])]}}, {"unit": 1})}
    for r in order.get("reserved_stock", []):
        sid = _stock_id(order["branch_id"], r["ingredient_id"])
        db["branch_stock"].update_one({"_id": sid}, {"$inc": {"reserved": -r["qty"], "wastage" if wasted_by else "consumed": r["qty"],
                                                                "on_hand": -r["qty"]}})
        cost = float((db["branch_stock"].find_one({"_id": sid}, {"unit_cost_pkr": 1}) or {}).get("unit_cost_pkr") or 0)
        movement_id = f"{order['order_no']}:{r['ingredient_id']}"
        db["stock_movements"].replace_one({"_id": movement_id}, {
            "_id": movement_id, "movement_id": movement_id, "movement_date": now.date().isoformat(),
            "branch_id": order["branch_id"], "ingredient_id": r["ingredient_id"], "movement_type": "WASTAGE" if wasted_by else "ORDER_CONSUMPTION",
            "qty_signed": -r["qty"], "unit": units.get(r["ingredient_id"]), "reference": order["order_no"],
            "reason": "Cancelled after cooking" if wasted_by else "Order completed", **({"by": wasted_by} if wasted_by else {}),
            "data_type": "LIVE", "unit_cost_pkr": cost, "value_pkr": round(-r["qty"] * cost, 2),
            "created_at": iso(now), "updated_at": iso(now)}, upsert=True)
        refresh_row(db, sid)                                   # keep status / value / suggested-buy in step (inventory.py)


# ------------------------------------------------------------------ order numbers
def _insert_with_number(db, doc: dict, year: int) -> dict:
    """ORD-2026-000001, ... (see app/numbering.py: atomic, and never reused even if the counter is reset)."""
    return insert_numbered(db, ORDERS, doc, counter="orders", prefix="ORD", year=year, number_field="order_no",
                           error_cls=lambda msg: OrderError(msg, 503))


# ------------------------------------------------------------------ placing an order
def create_order(db, *, source: str = "api", session_id: str | None = None, client_key: str | None = None,
                 by: str = "customer", account: str | None = None, now_fn=now_pkt, **details) -> dict:
    """Check, reserve stock, number and save a new order. Returns the saved order (see public()).
    `account` = the customer app account (phone) that was logged in when the order was placed (app/customers.py)."""
    if client_key:
        existing = db[ORDERS].find_one({"client_key": client_key})
        if existing:                                          # pressed twice: same order, nothing reserved twice
            return public(existing)
    draft = prepare_order(db, now_fn=now_fn, account=account, for_customer=source in abuse.CUSTOMER_SOURCES, **details)
    call = []
    if source in abuse.CUSTOMER_SOURCES and draft["order_type"] != "dine_in":   # the public: limits per phone / chat, and the
        # 📞 check. Guests at a table gave its PIN instead, and may order as often as they like.
        try:
            abuse.check_new_order(db, phone=draft["customer"]["phone"], session_id=session_id, now_fn=now_fn)
        except abuse.LimitReached as exc:
            raise OrderError(str(exc), 429)
        call = abuse.call_reasons(db, phone=draft["customer"]["phone"], total_pkr=draft["total_pkr"], now_fn=now_fn)
    needs = draft.pop("_needs")
    reserved = _reserve(db, draft["branch_id"], needs)
    points, promo = draft.get("points"), draft.get("promo")
    if promo:                                             # used up now, in one step (app/promos.py)
        from . import promos
        try:
            promo["use"] = promos.take(db, promo, phone=draft["customer"].get("phone"), now=now_fn())
        except promos.PromoError as exc:
            _release(db, draft["branch_id"], reserved)
            raise OrderError(str(exc), exc.status) from exc
    if points:                                            # off the balance now, in one step: they cannot be used twice
        from . import loyalty
        try:
            loyalty.take(db, points["phone"], points["used"])
        except loyalty.LoyaltyError as exc:
            _release(db, draft["branch_id"], reserved)
            if promo:
                promos.give_back(db, promo["use"])
            raise OrderError(str(exc), exc.status) from exc

    def undo() -> None:                                   # the order was not saved: stock and points go back
        _release(db, draft["branch_id"], reserved)
        if promo:
            promos.give_back(db, promo["use"])
        if points:
            loyalty.put_back(db, points["phone"], points["used"])
    now = now_fn()
    history = [{"status": PENDING, "at": iso(now), "by": by, "note": f"placed via {source}"}]
    status = PENDING
    if not call and _day_ready(db, draft["branch_id"]) and (config.ORDER_AUTO_ACCEPT or goes_direct(db, {**draft, "source": source})):
        status = CONFIRMED                                # (a 📞 order always waits for a person)
        history.append({"status": CONFIRMED, "at": iso(now), "by": "system", "note": "sent to the kitchen by itself"})
    doc = {**draft, "status": status, "status_history": history, "reserved_stock": reserved, "stock_state": "reserved",
           "source": source, "session_id": session_id, "client_key": client_key,
           "business_date": now.date().isoformat(), "created_at": iso(now), "updated_at": iso(now)}
    if account:
        doc["customer_account"] = account
    if doc["order_type"] == "dine_in":                    # the guests at the table now: their orders go on one bill
        try:
            doc["table_visit"] = table_access.get(db, doc["branch_id"], doc["table_no"], now_fn)["visit"]
        except table_access.TableError:                   # a branch without real tables
            pass
    if call:
        doc["call_to_confirm"] = {"reasons": call, "confirmed_by": None, "confirmed_at": None}
    for key in ("session_id", "client_key"):              # leave these OUT when empty: the unique index skips missing keys
        if doc[key] is None:
            del doc[key]
    try:
        _insert_with_number(db, doc, now.year)
    except DuplicateKeyError:
        undo()                                                # the other attempt won; give our reservation back
        return public(db[ORDERS].find_one({"client_key": client_key}))
    except Exception:
        undo()
        raise
    if promo:
        db["promo_uses"].update_one({"_id": promo["use"]}, {"$set": {"order_no": doc["order_no"]}})
    if points:
        loyalty.used(db, points["phone"], points["used"], now=now, by=by, order_no=doc["order_no"])
    if doc["order_type"] == "dine_in":                      # attach it to the guests seated at that table, if any
        from .reservations import link_order
        try:
            reservation_no = link_order(db, doc)
            if reservation_no:
                db[ORDERS].update_one({"_id": doc["_id"]}, {"$set": {"reservation_no": reservation_no}})
                doc["reservation_no"] = reservation_no
        except Exception:                                 # linking is a convenience; never fail the order for it
            log.exception("Could not link order %s to a reservation", doc["order_no"])
    log.info("Order %s placed (%s, %s, PKR %s)", doc["order_no"], doc["order_type"], doc["branch_id"], doc["total_pkr"])
    activity.log(db, "order.placed", by=by, branch_id=doc["branch_id"], ref=doc["order_no"], now=now,
                 detail=f"{ORDER_TYPE_LABELS.get(doc['order_type'], doc['order_type'])} via {source}, PKR {doc['total_pkr']:,}"
                 + (f"; call to confirm: {', '.join(call)}" if call else ""))
    return public(doc)


def goes_direct(db, order: dict) -> bool:
    """Straight to the kitchen, without "Accept"? Yes for guests at a table (they typed its PIN) and for customers with a
    finished order from this number. Everybody else waits until staff looked at the order. Each branch can switch it off."""
    from . import print_settings
    if order.get("source") not in abuse.CUSTOMER_SOURCES or needs_call(order) \
            or not print_settings.get(db, order["branch_id"])["direct_to_kitchen"]:
        return False
    return order["order_type"] == "dine_in" or abuse.known_customer(db, order["customer"].get("phone"))


def send_waiting(db, branch_id: str, now_fn=now_pkt) -> list:
    """The day was just started: the orders that would have gone straight to the kitchen go there now."""
    sent = []
    for o in db[ORDERS].find({"branch_id": branch_id, "status": PENDING}).sort("created_at", 1).limit(100):
        try:
            if goes_direct(db, o):
                change_status(db, o["_id"], CONFIRMED, by="system", now_fn=now_fn)
                sent.append(o["_id"])
        except Exception:                                 # it keeps waiting on the board; a person can accept it
            log.exception("Order %s could not go to the kitchen by itself", o["_id"])
    return sent


def _day_ready(db, branch_id: str) -> bool:
    from . import days                                   # here, not at the top: days uses modules that use orders
    return days.ready_for_orders(db, branch_id)


def needs_transfer(order: dict) -> bool:
    """An online-transfer order whose payment nobody has checked yet (a paid bill also counts as checked)."""
    pay = order.get("payment") or {}
    return pay.get("choice") == "online" and "transfer" in pay and not pay["transfer"].get("received_by") \
        and pay.get("status") != "paid"


def confirm_transfer(db, order_no: str, *, by: str = "staff", now_fn=now_pkt) -> dict:
    """Staff checked the bank / JazzCash / Easypaisa: the customer's transfer arrived."""
    order = db[ORDERS].find_one({"_id": order_no})
    if order is None:
        raise OrderError(f"Order {order_no} was not found.", 404)
    if (order.get("payment") or {}).get("choice") != "online":
        raise OrderError(f"Order {order_no} is not paid by online transfer.", 409)
    if not needs_transfer(order):
        return get_order(db, order_no)
    who, now = " ".join(str(by or "staff").split())[:60], now_fn()
    db[ORDERS].update_one({"_id": order_no, "payment.transfer.received_by": None},
                          {"$set": {"payment.transfer.received_by": who, "payment.transfer.received_at": iso(now),
                                    "updated_at": iso(now)}})
    activity.log(db, "order.transfer", by=who, branch_id=order["branch_id"], ref=order_no, now=now,
                 detail=f"Online transfer received (PKR {order['total_pkr']:,})")
    return get_order(db, order_no)


def needs_call(order: dict) -> bool:
    """A 📞 order that nobody has phoned yet."""
    flag = order.get("call_to_confirm")
    return bool(flag) and not flag.get("confirmed_by")


# ------------------------------------------------------------------ changing the status
def change_status(db, order_no: str, new_status: str, *, by: str = "staff", reason: str | None = None,
                  phone_confirmed: bool = False, rider_took: str | None = None, cooked: bool = False, now_fn=now_pkt) -> dict:
    """cooked: cancelling an order the kitchen already cooked (always so once it is READY): its ingredients are wastage, not
    back in stock.
    phone_confirmed: the person accepting a 📞 order says they called the customer (required to accept one).
    rider_took: "cash" / "card" / "online" the rider was paid at the door (app/riders.py; empty = what the customer chose)."""
    order = db[ORDERS].find_one({"_id": order_no})
    if order is None:
        raise OrderError(f"Order {order_no} was not found.", 404)
    current, kind = order["status"], order["order_type"]
    if new_status not in STATUSES:
        raise OrderError(f"Unknown status '{new_status}'. Use one of: {', '.join(STATUSES)}.")
    if new_status not in TRANSITIONS.get(current, set()):
        raise OrderError(f"Order {order_no} is '{status_label(order)}', so it cannot be changed to {new_status}.", 409)
    if new_status == OUT_FOR_DELIVERY and kind != "delivery":
        raise OrderError("Only delivery orders can go out for delivery.", 409)
    if new_status == COMPLETED and kind == "delivery" and current != OUT_FOR_DELIVERY:
        raise OrderError("A delivery order must go out for delivery before it can be completed.", 409)
    reason = " ".join(str(reason or "").split())[:200] or None
    if new_status in NEEDS_REASON and not reason:
        raise OrderError(f"Please give a reason to mark the order {new_status.lower()}.")
    if new_status in (REJECTED, CANCELLED) and order.get("bill_no"):
        raise OrderError(f"Order {order_no} is on bill {order['bill_no']}. Void that bill first (a manager approves it, and money "
                         "already paid goes back to the guest), then cancel the order.", 409)
    cooked = new_status == CANCELLED and (cooked or current in (READY, OUT_FOR_DELIVERY))
    if needs_transfer(order) and ((kind == "delivery" and new_status == OUT_FOR_DELIVERY)
                                  or (kind != "delivery" and new_status == COMPLETED)):
        raise OrderError("This order is paid by online transfer: check that the money arrived and press 'Transfer "
                         "received' before the food leaves.", 409)
    if current == PENDING and new_status == CONFIRMED and not _day_ready(db, order["branch_id"]):
        raise OrderError("Start the day first: orders can be accepted once the opening cash is counted (Start Day).", 409)
    calling = new_status == CONFIRMED and needs_call(order)
    if calling and not phone_confirmed:
        raise OrderError(f"Call the customer first ({', '.join(order['call_to_confirm']['reasons'])}). When they confirm, "
                         "accept with 'I called the customer' ticked.", 409)

    now = now_fn()
    to_set = {"status": new_status, "updated_at": iso(now)}
    if calling:
        to_set["call_to_confirm.confirmed_by"] = " ".join(str(by or "staff").split())[:60]
        to_set["call_to_confirm.confirmed_at"] = iso(now)
    if new_status in (REJECTED, CANCELLED):
        to_set["stock_state"] = "wasted" if cooked else "released"
    if new_status == COMPLETED:
        to_set["stock_state"] = "consumed"
        to_set["completed_at"] = iso(now)                  # "how was your food?" is asked some time after this
        if order.get("rider"):                             # the money the rider now holds, saved together with the status
            from . import riders
            held = riders.collected(db, order, rider_took, now)
            if held:
                to_set["rider_cash"] = held
    entry = {"status": new_status, "at": iso(now), "by": " ".join(str(by or "staff").split())[:60]}
    if reason:
        entry["note"] = reason
    unbilled = {"bill_no": {"$exists": False}, "bill_hold": {"$exists": False}} if new_status in (REJECTED, CANCELLED) else {}
    result = db[ORDERS].update_one({"_id": order_no, "status": current, **unbilled},          # only if nobody changed it meanwhile
                                   {"$set": to_set, "$push": {"status_history": entry}})
    if result.modified_count != 1:
        raise OrderError(f"Order {order_no} was just changed by someone else. Refresh and try again.", 409)

    # stock follows the status, exactly once: only the caller whose conditional update won gets here
    if order.get("stock_state") == "reserved":
        if cooked:
            _consume(db, order, now, wasted_by=entry["by"])
        elif new_status in (REJECTED, CANCELLED):
            _release(db, order["branch_id"], order.get("reserved_stock", []))
        elif new_status == COMPLETED:
            _consume(db, order, now)
    _points_follow(db, order, new_status, entry["by"], now_fn)
    if new_status in (REJECTED, CANCELLED) and (order.get("promo") or {}).get("use"):
        from . import promos
        promos.give_back(db, order["promo"]["use"])
    push.order_changed(db, order, new_status)                       # a message on the customer's phone (app/push.py)
    if new_status == COMPLETED and foodpanda.is_order(order):      # Foodpanda's rider took it: the bill settles itself
        foodpanda.settle(db, order_no, by=entry["by"], now_fn=now_fn)
    activity.log(db, "order.status", by=entry["by"], branch_id=order["branch_id"], ref=order_no, now=now,
                 detail=f"{current} -> {new_status}" + (f": {reason}" if reason else "")
                 + (" (customer called to confirm)" if calling else "") + (" (already cooked: wastage)" if cooked else ""))
    updated = get_order(db, order_no)
    if updated.get("whatsapp_to"):                    # placed on WhatsApp: tell the customer there (docs/WHATSAPP.md)
        try:
            from . import whatsapp
            whatsapp.order_update(db, updated, now_fn)
        except Exception:                             # a message that could not be sent never undoes the status
            log.exception("WhatsApp order update failed")
    return updated


def _points_follow(db, order: dict, new_status: str, by: str, now_fn) -> None:
    """Loyalty points follow the status (app/loyalty.py): completed = earned; cancelled or rejected = used points come back.
    Runs once, for the caller whose status change won. A problem here never undoes the status."""
    from . import loyalty
    try:
        used = order.get("points")
        if new_status in (REJECTED, CANCELLED) and used:
            loyalty.give_back(db, used["phone"], used["used"], now=now_fn(), by=by, order_no=order["_id"])
        elif new_status == COMPLETED:
            loyalty.settle(db, order["_id"], by=by, now_fn=now_fn)
    except Exception:
        log.exception("Points of order %s were not updated", order["_id"])


def cancel_by_customer(db, order_no: str, own_order_nos, now_fn=now_pkt) -> dict:
    """A customer may cancel only their OWN order (one placed in this chat), and only before the restaurant accepted it."""
    number = str(order_no or "").strip().upper()
    order = db[ORDERS].find_one({"_id": number}) if number in set(own_order_nos or ()) else None
    if order is None:
        raise OrderError("I can only cancel orders that were placed in this chat.", 404)
    if order["status"] != PENDING:
        raise OrderError(f"Order {order['order_no']} is '{status_label(order)}', so it can no longer be cancelled here. "
                         "Please call the restaurant.", 409)
    return change_status(db, order["order_no"], CANCELLED, by="customer", reason="Cancelled by the customer in chat",
                         now_fn=now_fn)


# ------------------------------------------------------------------ reading orders
def public(order: dict) -> dict:
    """The order as the API and staff see it: without the internal keys that link it to a chat session."""
    return {k: v for k, v in order.items() if k not in ("_id", "session_id", "client_key")}


def get_order(db, order_no: str) -> dict:
    order = db[ORDERS].find_one({"_id": order_no})
    if order is None:
        raise OrderError(f"Order {order_no} was not found.", 404)
    return public(order)


def list_orders(db, *, branch_id: str | None = None, statuses=None, order_type: str | None = None,
                business_date: str | None = None, session_id: str | None = None, order_nos=None,
                oldest_first: bool = False, limit: int = 100) -> list:
    query: dict = {}
    if branch_id:
        query["branch_id"] = branch_id
    if statuses:
        query["status"] = {"$in": list(statuses)}
    if order_type:
        query["order_type"] = order_type
    if business_date:
        query["business_date"] = business_date
    if session_id:
        query["session_id"] = session_id
    if order_nos is not None:
        query["_id"] = {"$in": list(order_nos)}
    cursor = db[ORDERS].find(query).sort("_id", 1 if oldest_first else -1).limit(max(1, min(int(limit), 500)))
    return [public(o) for o in cursor]


def customer_view(order: dict) -> dict:
    """What a customer may see about their order (phone masked, no internal fields)."""
    view = {"order_no": order["order_no"], "type": ORDER_TYPE_LABELS.get(order["order_type"]), "branch": order["branch_name"],
            "status": order["status"], "status_text": status_label(order),
            "items": [f"{ln['qty']} x {ln['item_name']}{size_suffix(ln.get('size'))}" + deal_contents(ln)
                      for ln in order["lines"]],
            "subtotal_pkr": order["subtotal_pkr"], "total_pkr": order["total_pkr"],
            "payment": order.get("payment", {}).get("method"), "placed_at": order.get("created_at"),
            "paid": order.get("payment", {}).get("status") == "paid"}
    if order.get("promo"):
        view["promo"] = {"code": order["promo"]["code"], "amount_pkr": order["promo"]["amount"]}
    if order.get("points"):
        view["points_used"] = order["points"]["used"]
    if order.get("delivery_fee_pkr") is not None:
        view["delivery_fee_pkr"] = order["delivery_fee_pkr"]
    if order.get("estimated_minutes") and order["status"] in (PENDING, CONFIRMED):
        view["kitchen_estimate_minutes"] = order["estimated_minutes"]
    if order.get("table_no"):
        view["table_no"] = order["table_no"]
    if order.get("delivery"):
        view["delivery_address"] = order["delivery"]["address"]
        if order["delivery"].get("area"):
            view["delivery_area"] = order["delivery"]["area"]
        if order.get("delivery_minutes") and order["status"] in (PENDING, CONFIRMED, READY, OUT_FOR_DELIVERY):
            view["delivery_minutes"] = order["delivery_minutes"]
        for key, label in (("landmark", "landmark"), ("instructions", "delivery_instructions")):
            if order["delivery"].get(key):
                view[label] = order["delivery"][key]
    if order.get("rider") and order["status"] == OUT_FOR_DELIVERY:      # only while the food is on its way
        from .riders import local_phone
        view["rider"] = {"name": order["rider"]["name"], "phone": local_phone(order["rider"]["phone"])}
    if order.get("pickup_at"):
        view["pickup_time"] = order["pickup_at"][11:16]
    if order["status"] not in (REJECTED, CANCELLED) and needs_transfer(order):
        view["transfer_details"] = (f"Please send PKR {order['total_pkr']:,} to: {config.PAYMENT_ONLINE_DETAILS} and use "
                                    f"{order['order_no']} as the reference." if config.PAYMENT_ONLINE_DETAILS else
                                    "The restaurant will call you with the account details for the transfer.")
    if order["status"] in (REJECTED, CANCELLED):
        last = (order.get("status_history") or [{}])[-1]
        view["reason"] = last.get("note")
    if order["status"] == PENDING and needs_call(order):
        view["phone_check"] = "The restaurant will call this number to confirm the order before cooking it."
    return view
