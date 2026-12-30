"""
RIDERS - who carries which delivery, and the cash they collect. See docs/RIDERS.md.

    staff choose a rider  ─┐
                           ├─► READY ──"Nikal gaya"──► OUT_FOR_DELIVERY ──"Cash mila"──► COMPLETED
    or the rider takes it ─┘                                                               │
                                     order.rider_cash {amount, status: "with_rider"} ◄─────┘
    the rider hands the cash in, staff count and confirm ──► normal cash payments on the bills (so Day Close is right)

* A rider is NOT a staff account: phone number + name + PIN (4-6 digits, set by staff), one or more branches. They log in on
  the customer app's address at /#/rider with their phone number OR name, plus the PIN, and see only delivery orders.
* Cash a rider holds is not in the drawer yet. Nothing is recorded as paid until staff confirm it, and then it is an ordinary
  bill payment of the open day. A shortage needs a note and a manager's approval, and becomes a cash-out of the drawer.
* Card on delivery: the rider brings the slip; staff confirm it the same way (a card payment on the bill).
* Raast at the door: the guest scans the code on the rider's phone. Staff look in the bank app and confirm it (docs/RAAST.md).

    riders           {_id: phone, name, name_key, branch_ids, active, pin_hash, pin_salt, pin_rounds, failed, locked_until}
    rider_sessions   login tokens (only their SHA-256 is stored)
    rider_handins    one per hand-in: {rider, name, branch_id, order_nos, expected, counted, difference, note, by, at}
    orders.rider     {phone, name, at, by}         orders.rider_cash  {phone, name, amount, status, at}
"""
import logging
import secrets
from datetime import datetime, timedelta, timezone

from chatbot.clock import now_pkt
from . import activity, bills, config, days, orders, raast
from . import staff as staff_service
from .common import clean, iso
from .customers import CustomerError, _pin_matches, _token_id, check_new_pin
from .money import money, out
from .staff import hash_pin

log = logging.getLogger(__name__)

RIDERS, SESSIONS, HANDINS = "riders", "rider_sessions", "rider_handins"
WITH_RIDER, CARD_SLIP, ONLINE_CHECK, HANDED_IN = "with_rider", "card_slip", "online_check", "handed_in"
UNSETTLED = [WITH_RIDER, CARD_SLIP, ONLINE_CHECK]               # collected at the door, not on the bill yet
TOOK = {"cash": WITH_RIDER, "card": CARD_SLIP, "online": ONLINE_CHECK}
ON_THE_WAY = (orders.READY, orders.OUT_FOR_DELIVERY)


class RiderError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def local_phone(phone: str | None) -> str:
    """'+923001234567' -> '0300 1234567', the way people write and dial it here."""
    p = str(phone or "")
    return f"0{p[3:6]} {p[6:]}" if p.startswith("+92") and len(p) == 13 else p


def public(r: dict) -> dict:
    return {"phone": r["_id"], "phone_text": local_phone(r["_id"]), "name": r["name"], "branch_ids": r["branch_ids"],
            "active": bool(r.get("active")), "last_login_at": r.get("last_login_at")}


# ------------------------------------------------------------------ staff add and change riders
def _check(db, name, branch_ids, phone: str | None = None) -> tuple:
    name = clean(name, 40)
    if len(name) < 2:
        raise RiderError("Please enter the rider's name.")
    if db[RIDERS].find_one({"name_key": name.lower(), "_id": {"$ne": phone}}, {"_id": 1}):
        raise RiderError(f"There is already a rider called {name}. Add a second name or a letter, e.g. '{name} K', because "
                         "riders can log in with their name.", 409)
    known = {b["_id"] for b in db["branches"].find({}, {"_id": 1})}
    chosen = [b for b in dict.fromkeys(branch_ids or []) if b in known]
    if not chosen:
        raise RiderError("Choose at least one branch for the rider.")
    return name, chosen


def _pin(pin, phone: str) -> dict:
    try:
        return hash_pin(check_new_pin(pin, phone))
    except CustomerError as exc:
        raise RiderError(str(exc).replace("your phone number", "the phone number"))


def add(db, *, name, phone, pin, branch_ids, by: str = "staff", now_fn=now_pkt) -> dict:
    number = orders.normalize_phone(phone)
    if not number:
        raise RiderError("Please enter a Pakistani mobile number, e.g. 0300 1234567.")
    if db[RIDERS].find_one({"_id": number}, {"_id": 1}):
        raise RiderError("A rider with this phone number already exists.", 409)
    name, chosen = _check(db, name, branch_ids, number)
    now = now_fn()
    db[RIDERS].insert_one({"_id": number, "name": name, "name_key": name.lower(), "branch_ids": chosen, "active": True,
                           **_pin(pin, number), "failed": 0, "locked_until": None, "created_at": iso(now), "updated_at": iso(now)})
    activity.log(db, "rider.added", by=by, ref=name, now=now)
    return public(db[RIDERS].find_one({"_id": number}))


def update(db, phone: str, *, name=None, branch_ids=None, active: bool | None = None, new_pin=None, by: str = "staff",
           now_fn=now_pkt) -> dict:
    r = db[RIDERS].find_one({"_id": phone})
    if r is None:
        raise RiderError("That rider was not found.", 404)
    now = now_fn()
    name, chosen = _check(db, r["name"] if name is None else name, r["branch_ids"] if branch_ids is None else branch_ids, phone)
    change = {"name": name, "name_key": name.lower(), "branch_ids": chosen, "updated_at": iso(now)}
    if active is not None:
        change["active"] = bool(active)
    if new_pin:
        change.update({**_pin(new_pin, phone), "failed": 0, "locked_until": None})
    db[RIDERS].update_one({"_id": phone}, {"$set": change})
    if new_pin or active is False:                         # a new PIN or "switched off" ends every login at once
        db[SESSIONS].delete_many({"phone": phone})
    activity.log(db, "rider.changed", by=by, ref=name, now=now,
                 detail=", ".join(x for x in ("new PIN" if new_pin else "", "" if active is None else
                                              "switched on" if active else "switched off") if x) or "details")
    return public(db[RIDERS].find_one({"_id": phone}))


def list_riders(db, branch_id: str | None = None, active_only: bool = True) -> list:
    query: dict = {"active": True} if active_only else {}
    if branch_id:
        query["branch_ids"] = branch_id
    return [public(r) for r in db[RIDERS].find(query).sort("name_key", 1)]


# ------------------------------------------------------------------ the rider logs in
def login(db, who, pin, *, now_fn=now_pkt) -> dict:
    """Phone number or name, plus the PIN -> {"token", "rider"}. Wrong PINs pause the login, as for customers."""
    now = now_fn()
    text = clean(who, 60)
    r = db[RIDERS].find_one({"_id": orders.normalize_phone(text)}) if orders.normalize_phone(text) else \
        db[RIDERS].find_one({"name_key": text.lower()})
    if r is None or not r.get("active"):
        _pin_matches({"pin_hash": "00", "pin_salt": "00", "pin_rounds": config.STAFF_PIN_ROUNDS}, pin or "x")   # same time
        raise RiderError("Naam / number ya PIN ghalat hai.", 401)
    if r.get("locked_until") and r["locked_until"] > iso(now):
        raise RiderError(f"Bohat dafa ghalat PIN. {r['locked_until'][11:16]} ke baad koshish karein, ya manager se naya PIN "
                         "lein.", 423)
    if not _pin_matches(r, pin):
        failed = int(r.get("failed") or 0) + 1
        lock = failed >= config.CUSTOMER_MAX_FAILED_LOGINS
        db[RIDERS].update_one({"_id": r["_id"]}, {"$set": {
            "failed": 0 if lock else failed,
            "locked_until": iso(now + timedelta(minutes=config.CUSTOMER_LOCK_MINUTES)) if lock else None}})
        if lock:
            activity.log(db, "rider.login_paused", by=r["name"], ref=r["name"], now=now, detail="too many wrong PINs")
        raise RiderError("Naam / number ya PIN ghalat hai.", 401)
    db[RIDERS].update_one({"_id": r["_id"]}, {"$set": {"failed": 0, "locked_until": None, "last_login_at": iso(now)}})
    token, life = secrets.token_urlsafe(32), timedelta(hours=config.RIDER_SESSION_HOURS)
    db[SESSIONS].insert_one({"_id": _token_id(token), "phone": r["_id"], "expires": iso(now + life),
                             "expires_at": datetime.now(timezone.utc).replace(tzinfo=None) + life})
    return {"token": token, "rider": public(r)}


def for_token(db, token: str | None, *, now_fn=now_pkt) -> dict | None:
    if not token or len(token) > 200:
        return None
    session = db[SESSIONS].find_one({"_id": _token_id(token)})
    if session is None or session["expires"] <= iso(now_fn()):
        return None
    return db[RIDERS].find_one({"_id": session["phone"], "active": True})


def logout(db, token: str) -> None:
    db[SESSIONS].delete_one({"_id": _token_id(token)})


# ------------------------------------------------------------------ who carries the order
def _delivery(db, order_no: str) -> dict:
    o = db["orders"].find_one({"_id": str(order_no or "").strip().upper()})
    if o is None or o["order_type"] != "delivery":
        raise RiderError("Yeh delivery order nahi mila.", 404)
    return o


def assign(db, order_no: str, phone: str | None, *, by: str = "staff", now_fn=now_pkt) -> dict:
    """Staff choose (or change, or with phone=None remove) the rider of a ready or travelling order."""
    o = _delivery(db, order_no)
    if o["status"] not in ON_THE_WAY:
        raise RiderError("A rider can be chosen when the order is ready or out for delivery.", 409)
    now = now_fn()
    if phone:
        r = db[RIDERS].find_one({"_id": phone, "active": True})
        if r is None or o["branch_id"] not in r["branch_ids"]:
            raise RiderError("That rider does not work at this branch.", 409)
        change = {"$set": {"rider": {"phone": r["_id"], "name": r["name"], "at": iso(now), "by": clean(by, 60)},
                           "updated_at": iso(now)}}
    else:
        change = {"$unset": {"rider": ""}, "$set": {"updated_at": iso(now)}}
    done = db["orders"].update_one({"_id": o["_id"], "status": {"$in": list(ON_THE_WAY)}}, change)
    if done.matched_count != 1:
        raise RiderError("The order was just changed by someone else. Refresh.", 409)
    activity.log(db, "rider.assigned", by=by, branch_id=o["branch_id"], ref=o["_id"], now=now,
                 detail=r["name"] if phone else "rider removed")
    return orders.get_order(db, o["_id"])


def take(db, rider: dict, order_no: str, *, now_fn=now_pkt) -> dict:
    """The rider takes a ready order nobody has yet. Two riders tapping together: only the first one gets it."""
    o = _delivery(db, order_no)
    if o["branch_id"] not in rider["branch_ids"]:
        raise RiderError("Yeh order aap ki branch ka nahi hai.", 403)
    now = now_fn()
    done = db["orders"].update_one({"_id": o["_id"], "status": orders.READY, "rider": {"$exists": False}},
                                   {"$set": {"rider": {"phone": rider["_id"], "name": rider["name"], "at": iso(now),
                                                       "by": "rider"}, "updated_at": iso(now)}})
    if done.modified_count != 1:
        raise RiderError("Yeh order kisi aur rider ne le liya hai.", 409)
    activity.log(db, "rider.assigned", by=f"rider {rider['name']}", branch_id=o["branch_id"], ref=o["_id"], now=now,
                 detail=f"{rider['name']} took it")
    return orders.get_order(db, o["_id"])


def _own(db, rider: dict, order_no: str) -> dict:
    o = _delivery(db, order_no)
    if (o.get("rider") or {}).get("phone") != rider["_id"]:
        raise RiderError("Yeh order aap ke paas nahi hai.", 403)
    return o


def release(db, rider: dict, order_no: str, *, now_fn=now_pkt) -> None:
    o = _own(db, rider, order_no)
    done = db["orders"].update_one({"_id": o["_id"], "status": orders.READY, "rider.phone": rider["_id"]},
                                   {"$unset": {"rider": ""}, "$set": {"updated_at": iso(now_fn())}})
    if done.modified_count != 1:
        raise RiderError("Nikalne ke baad order wapas nahi ho sakta. Restaurant ko call karein.", 409)


def start(db, rider: dict, order_no: str, *, now_fn=now_pkt) -> dict:
    o = _own(db, rider, order_no)
    if orders.needs_transfer(o):
        raise RiderError("Is order ki online payment abhi check nahi hui. Counter se poochein.", 409)
    return _move(db, o["_id"], orders.OUT_FOR_DELIVERY, rider, now_fn=now_fn)


def deliver(db, rider: dict, order_no: str, took: str | None = None, *, now_fn=now_pkt) -> dict:
    """took: "cash", "card" or "online" (Raast QR) - what the customer paid with at the door (not needed when nothing is left to pay)."""
    o = _own(db, rider, order_no)
    return _move(db, o["_id"], orders.COMPLETED, rider, took=took, now_fn=now_fn)


def _move(db, no: str, status: str, rider: dict, took: str | None = None, now_fn=now_pkt) -> dict:
    try:
        return orders.change_status(db, no, status, by=f"rider {rider['name']}", rider_took=took, now_fn=now_fn)
    except orders.OrderError as exc:
        raise RiderError(str(exc), exc.status)


# ------------------------------------------------------------------ the money at the door
def due(db, order: dict) -> int | float:
    """What is still to be paid for this order. With a bill: what is left on it (minus what a rider already collected for
    another order on the same bill). Without one: what the bill will be (total, tax and delivery fee)."""
    if (order.get("payment") or {}).get("status") == "paid" or (
            (order.get("payment") or {}).get("choice") == "online" and not orders.needs_transfer(order)):
        return 0
    bill = bills.bill_for_order(db, order["order_no"])
    if bill:
        other = [o["rider_cash"]["amount"] for o in db["orders"].find({
            "bill_no": bill["bill_no"], "_id": {"$ne": order["order_no"]},
            "rider_cash.status": {"$in": UNSETTLED}}, {"rider_cash": 1})]
        return max(0, out(money(bill["balance"]) - sum((money(x) for x in other), money(0))))
    return out(bills.amounts({"subtotal": order["subtotal_pkr"], "points_orders": (order.get("points") or {}).get("used"),
                              "discount": {"amount": (order.get("promo") or {}).get("amount", 0)},
                              "delivery_fee": order.get("delivery_fee_pkr"),
                              "tax_percent": config.TAX_PERCENT})["total"])


def collected(db, order: dict, took: str | None, now: datetime) -> dict | None:
    """Called by orders.change_status when an order with a rider is delivered: what the rider now holds, or None."""
    amount = due(db, order)
    if not amount:
        return None
    if took is not None and took not in TOOK:
        raise RiderError("took must be cash, card or online.")
    took = took or ("card" if (order.get("payment") or {}).get("choice") == "card" else "cash")
    r = order["rider"]
    return {"phone": r["phone"], "name": r["name"], "amount": amount, "at": iso(now),
            "status": TOOK[took]}


def _held(db, query: dict) -> list:
    """Delivered orders whose money is still with a rider. A bill the cashier already closed no longer counts."""
    return list(db["orders"].find({"rider_cash.status": {"$in": UNSETTLED}, "payment.status": {"$ne": "paid"},
                                   **query}).sort("rider_cash.at", 1))


def outstanding(db, branch_id: str) -> list:
    """Per rider, what they still have to hand in: [{phone, name, cash, orders: [...], cards: [...]}], most cash first."""
    found: dict = {}
    for o in _held(db, {"branch_id": branch_id}):
        c = o["rider_cash"]
        row = found.setdefault(c["phone"], {"phone": c["phone"], "name": c["name"], "cash": money(0), "orders": [], "cards": []})
        item = {"order_no": o["_id"], "amount": c["amount"], "at": c["at"], "customer": (o.get("customer") or {}).get("name")}
        if c["status"] == WITH_RIDER:
            row["cash"] += money(c["amount"])
            row["orders"].append(item)
        else:
            row["cards"].append({**item, "online": c["status"] == ONLINE_CHECK})
    return sorted(({**r, "cash": out(r["cash"])} for r in found.values()), key=lambda r: (-r["cash"], r["name"]))


def _pay(db, order: dict, method: str, by: str, reference=None, now_fn=now_pkt):
    """The rider's money becomes an ordinary payment on the order's bill (made now if there is none)."""
    bill = bills.bill_for_order(db, order["_id"]) or bills.create_bill(db, order_nos=[order["_id"]], by=by, now_fn=now_fn)
    amount = min(money(order["rider_cash"]["amount"]), money(bill["balance"]))
    if amount > 0:
        bills.record_payment(db, bill["bill_no"], method=method, amount=out(amount), by=by, now_fn=now_fn,
                             reference=reference or f"rider {order['rider_cash']['name']}")
    return amount


def _claim(db, order: dict, status: str) -> bool:
    """Only one person can confirm an order's money, even when two press the button together."""
    return db["orders"].update_one({"_id": order["_id"], "rider_cash.status": status},
                                   {"$set": {"rider_cash.status": HANDED_IN}}).modified_count == 1


def hand_in(db, *, branch_id: str, phone: str, order_nos: list, counted, note=None, approved_by=None, by: str = "staff",
            now_fn=now_pkt) -> dict:
    """Staff counted the cash a rider brought for these orders. Exact: done. Less: a note and a manager are needed, and the
    missing amount is taken out of the drawer's expected cash. More: the extra goes into the drawer as cash in."""
    try:
        days.require_open_day(db, branch_id)
        given = money(counted)
    except days.DayError as exc:
        raise RiderError(str(exc), exc.status)
    except ValueError as exc:
        raise RiderError(str(exc))
    wanted = {str(n) for n in order_nos or []}
    held = [o for o in _held(db, {"branch_id": branch_id, "rider_cash.phone": phone})
            if o["rider_cash"]["status"] == WITH_RIDER and o["_id"] in wanted]
    if not held or len(held) != len(wanted):
        raise RiderError("Choose the orders the rider is handing in. (If the list just changed, check it again.)", 409)
    if given < 0:
        raise RiderError("The counted cash cannot be negative.")
    expected = sum((money(o["rider_cash"]["amount"]) for o in held), money(0))
    name, why = held[0]["rider_cash"]["name"], clean(note, 200)
    if given < expected:
        if len(why) < 3:
            raise RiderError(f"PKR {out(expected - given):,} is missing. Write a note about why.")
        staff_service.approver_name(db, approved_by, None, "cash_out.approve")       # ApprovalError when nobody approved
    now, paid, done, problems = now_fn(), money(0), [], []
    for o in held:
        if not _claim(db, o, WITH_RIDER):
            problems.append(f"{o['_id']} was just confirmed by someone else")
            continue
        try:
            paid += _pay(db, o, "cash", by, now_fn=now_fn)
            done.append(o["_id"])
        except Exception as exc:                           # e.g. the bill was changed at this moment: keep it with the rider
            log.exception("hand-in of %s failed", o["_id"])
            db["orders"].update_one({"_id": o["_id"]}, {"$set": {"rider_cash.status": WITH_RIDER}})
            problems.append(f"{o['_id']}: {exc}")
    if problems:                                           # the count was for all of them, so the difference is unknown
        raise RiderError(f"Recorded: {', '.join(done) or 'none'}. Not recorded: {'; '.join(problems)}. Count the rest again.", 409)
    difference = given - paid
    if difference != 0:
        days.add_cash_move(db, branch_id=branch_id, kind="IN" if difference > 0 else "OUT", amount=out(abs(difference)), by=by,
                           reason=f"Rider {name}: {'extra' if difference > 0 else 'short'} cash" + (f" ({why})" if why else ""),
                           approved_by=approved_by, now_fn=now_fn)
    doc = {"_id": secrets.token_hex(8), "rider": phone, "name": name, "branch_id": branch_id, "order_nos": done,
           "expected": out(expected), "counted": out(given), "difference": out(given - expected), "note": why or None,
           "by": clean(by, 60), "at": iso(now)}
    db[HANDINS].insert_one(doc)
    activity.log(db, "rider.cash", by=by, branch_id=branch_id, ref=name, now=now,
                 detail=f"handed in PKR {out(given):,} of {out(expected):,} for {len(done)} orders" + (f": {why}" if why else ""))
    return doc


def confirm_card(db, order_no: str, *, reference=None, by: str = "staff", now_fn=now_pkt) -> None:
    """Staff got the card slip of a delivery, or saw its Raast payment in the bank app: record the payment on the bill."""
    o = _delivery(db, order_no)
    was = (o.get("rider_cash") or {}).get("status")
    if was not in (CARD_SLIP, ONLINE_CHECK) or not _claim(db, o, was):
        raise RiderError("This payment was already confirmed.", 409)
    try:
        _pay(db, o, "card" if was == CARD_SLIP else "online", by, reference=clean(reference, 80), now_fn=now_fn)
    except (bills.BillError, days.DayError) as exc:
        db["orders"].update_one({"_id": o["_id"]}, {"$set": {"rider_cash.status": was}})
        raise RiderError(str(exc), exc.status)


def hand_ins(db, branch_id: str, limit: int = 20) -> list:
    return list(db[HANDINS].find({"branch_id": branch_id}).sort("at", -1).limit(limit))


# ------------------------------------------------------------------ the rider's phone screen
def _rider_view(db, o: dict, mine: bool) -> dict:
    """An order as a rider sees it. The customer's name and number only for their own order, until it is delivered."""
    d = o.get("delivery") or {}
    amount = due(db, orders.public(o))
    view = {"order_no": o["_id"], "status": o["status"], "area": d.get("area"), "address": d.get("address"),
            "items": [f"{ln['qty']} x {ln['item_name']}{orders.size_suffix(ln.get('size'))}{orders.deal_contents(ln)}"
                      for ln in o["lines"]],
            "due_pkr": amount, "pays_with": (o.get("payment") or {}).get("choice") or "cash",
            "payment_waiting": orders.needs_transfer(o), "branch": o.get("branch_name")}
    if mine:
        view.update({"customer": (o.get("customer") or {}).get("name"), "phone": (o.get("customer") or {}).get("phone"),
                     "landmark": d.get("landmark"), "instructions": d.get("instructions"), "note": o.get("note")})
        if o["status"] == orders.OUT_FOR_DELIVERY:                # the guest can scan and pay at the door
            view["raast"] = raast.qr(db, o["branch_id"], amount)
    return view


def board(db, rider: dict, *, now_fn=now_pkt) -> dict:
    """Everything on the rider's screen: ready orders to take, their own orders, today's deliveries, the cash they hold."""
    ready = db["orders"].find({"order_type": "delivery", "status": orders.READY, "rider": {"$exists": False},
                               "branch_id": {"$in": rider["branch_ids"]}}).sort("_id", 1).limit(30)
    mine = db["orders"].find({"rider.phone": rider["_id"], "status": {"$in": list(ON_THE_WAY)}}).sort("_id", 1).limit(30)
    today = db["orders"].find({"rider.phone": rider["_id"], "status": orders.COMPLETED, "completed_at": {
        "$gte": iso(now_fn().replace(hour=0, minute=0, second=0, microsecond=0))}}).sort("completed_at", -1).limit(60)
    held = _held(db, {"rider_cash.phone": rider["_id"]})
    return {"rider": public(rider), "ready": [_rider_view(db, o, False) for o in ready],
            "mine": [_rider_view(db, o, True) for o in mine],
            "today": [{"order_no": o["_id"], "at": o["completed_at"][11:16], "area": (o.get("delivery") or {}).get("area"),
                       "amount": (o.get("rider_cash") or {}).get("amount") or 0,
                       "money": "done" if (o.get("payment") or {}).get("status") == "paid" else
                       (o.get("rider_cash") or {}).get("status")} for o in today],
            "cash_pkr": out(sum((money(o["rider_cash"]["amount"]) for o in held if o["rider_cash"]["status"] == WITH_RIDER),
                                money(0))),
            "card_slips": sum(o["rider_cash"]["status"] == CARD_SLIP for o in held),
            "restaurant_phone": config.RESTAURANT_PHONE or None}
