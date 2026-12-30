"""
LOYALTY POINTS (docs/LOYALTY.md): customers earn points on completed orders and use them as money off.

    earn     1 point for every PKR 10 of FOOD actually paid for (LOYALTY_PKR_PER_POINT). Not on the delivery fee, tax, tips,
             or the part paid with points or a discount.
    stamps   the orders counted for the bonus (`orders`) + extra stamps for a friend who joined (`extra`, app/rewards.py)
    bonus    every 10th stamp gives extra points (LOYALTY_BONUS_EVERY, LOYALTY_BONUS_POINTS). Orders below
             LOYALTY_BONUS_MIN_ORDER_PKR do not count towards it, so ten cups of tea are not ten orders.
    use      1 point = PKR 1 off the food. At most LOYALTY_MAX_PERCENT of the food on one order, and only from
             LOYALTY_MIN_POINTS points. The customer uses them at checkout; staff can use them on the bill.
    who      a known phone number: an app account, or a WhatsApp customer. Guests and walk-ins without one earn nothing.

    loyalty       one document per phone: {_id: "+92...", name, points, earned, used, orders, extra}
    loyalty_log   every change, for the customer's history and for staff: {phone, kind, points (+/-), order_no, bill_no, at, by}

On an order:   points        {phone, used}      points used at checkout (total_pkr already has them taken off)
               points_earned number             what the order has given so far (missing = not settled yet)
               points_phone  phone              set by staff when a member orders without the app (dine-in)

HOW IT STAYS CORRECT
    * using points is ONE conditional update ("only if the balance is still enough"), so two phones cannot spend them twice;
    * what an order earns is worked out again whenever its bill changes (discount, points, void), and only the DIFFERENCE is
      added or taken back. Calling settle() ten times gives the points once;
    * a cancelled or rejected order gives its used points back;
    * the app does not check that a new account really owns its number. So points that were earned on WhatsApp BEFORE the
      account was made are locked ("needs_whatsapp") until that number writes to us on WhatsApp, which proves it.
"""
import logging
from datetime import datetime

from chatbot.clock import now_pkt
from . import activity, config
from .common import clean, iso
from .money import money
from .orders import mask_phone, normalize_phone

log = logging.getLogger("urban_tandoor.loyalty")
ACCOUNTS, LOG = "loyalty", "loyalty_log"
EARN, BONUS, USE, BACK, CORRECTION, SPIN, STAMP, UNSTAMP = "earn", "bonus", "use", "back", "correction", "spin", "stamp", "unstamp"
KIND_LABELS = {EARN: "Earned", BONUS: "Bonus", USE: "Used", BACK: "Given back", CORRECTION: "Corrected", SPIN: "Wheel",
               STAMP: "Extra stamp (friend)", UNSTAMP: "Stamp taken back"}


class LoyaltyError(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ the on/off switch (staff app -> Loyalty)
def is_on(db) -> bool:
    from .menu_settings import _get
    return _get(db, "loyalty_on", config.LOYALTY_ENABLED)


def set_on(db, on: bool, *, by: str, now_fn=now_pkt) -> bool:
    """Off: nobody earns or uses points. The balances stay, and are there again when it is switched on."""
    db["menu_settings"].update_one({"_id": "menu"}, {"$set": {"loyalty_on": bool(on)}}, upsert=True)
    activity.log(db, "loyalty.settings", by=by, detail="Points switched " + ("on" if on else "off"), now=now_fn())
    return bool(on)


# ------------------------------------------------------------------ who, and how many points
def member_of(order: dict) -> str | None:
    """The phone number whose points this order counts for, or None (a guest)."""
    return order.get("customer_account") or order.get("points_phone")


def lock_for_new_account(db, phone: str) -> None:
    """Called when an app account is made: points already on this number were earned on WhatsApp."""
    db[ACCOUNTS].update_one({"_id": phone}, {"$set": {"needs_whatsapp": True}})


def proved_on_whatsapp(db, phone: str) -> None:
    """A WhatsApp message came from this number (WhatsApp has checked it): its points are open."""
    db[ACCOUNTS].update_one({"_id": phone, "needs_whatsapp": True}, {"$unset": {"needs_whatsapp": ""}})


def is_locked(db, phone: str) -> bool:
    return db[ACCOUNTS].find_one({"_id": phone, "needs_whatsapp": True}, {"_id": 1}) is not None


def balance(db, phone: str | None) -> int:
    doc = db[ACCOUNTS].find_one({"_id": phone}, {"points": 1}) if phone else None
    return max(0, int((doc or {}).get("points") or 0))


def usable(db, phone: str | None, food, already: int = 0, not_these: int = 0) -> int:
    """How many points can be used now on food worth `food` (0 = none). already = points used on it before;
    not_these = points of the balance that cannot be used here (earned by this same bill)."""
    have = balance(db, phone) - int(not_these)
    if not is_on(db) or have < max(1, config.LOYALTY_MIN_POINTS) or is_locked(db, phone):
        return 0
    most = int(money(food) * money(config.LOYALTY_MAX_PERCENT) / 100) - int(already)
    return max(0, min(have, most))


def points_for(food) -> int:
    """The points for this much food (whole points, rounded down)."""
    return max(0, int(money(food) / money(config.LOYALTY_PKR_PER_POINT)))


def _note(db, phone: str, kind: str, points: int, *, now: datetime, by: str, order_no=None, bill_no=None) -> None:
    db[LOG].insert_one({"phone": phone, "kind": kind, "points": int(points), "order_no": order_no, "bill_no": bill_no,
                        "at": iso(now), "by": clean(by) or "system"})


# ------------------------------------------------------------------ using points
def take(db, phone: str, points: int) -> None:
    """Take points off the balance, only if they are still there. Followed by used() once the order or bill is saved, or by
    put_back() when that failed."""
    done = db[ACCOUNTS].update_one({"_id": phone, "points": {"$gte": int(points)}},
                                   {"$inc": {"points": -int(points), "used": int(points)}})
    if done.modified_count != 1:
        raise LoyaltyError("The points balance has changed. Please check the order again.")


def put_back(db, phone: str, points: int) -> None:
    db[ACCOUNTS].update_one({"_id": phone}, {"$inc": {"points": int(points), "used": -int(points)}})


def used(db, phone: str, points: int, *, now: datetime, by: str, order_no=None, bill_no=None) -> None:
    _note(db, phone, USE, -int(points), now=now, by=by, order_no=order_no, bill_no=bill_no)


def give_back(db, phone: str, points: int, *, now: datetime, by: str, order_no=None, bill_no=None) -> None:
    """An order was cancelled or rejected, or a bill was voided: the points used on it return to the customer."""
    put_back(db, phone, points)
    _note(db, phone, BACK, int(points), now=now, by=by, order_no=order_no, bill_no=bill_no)


# ------------------------------------------------------------------ earning
def _food_paid(db, order: dict) -> object:
    """The food of this order that is really paid for: its subtotal minus points, and minus its share of the bill's discount
    and of the points staff used on the bill. 0 when its bill was voided and it has not been billed again."""
    food = money(order["subtotal_pkr"])
    own = food - money((order.get("points") or {}).get("used", 0))
    if not order.get("bill_no"):                         # on a bill the promo code is a part of the bill's discount
        return money(0) if db["bills"].find_one({"order_nos": order["_id"], "status": "VOID"}, {"_id": 1}) \
            else own - money((order.get("promo") or {}).get("amount", 0))
    bill = db["bills"].find_one({"_id": order["bill_no"]})
    if bill is None or money(bill["subtotal"]) <= 0:
        return own
    off = money((bill.get("discount") or {}).get("amount", 0)) + money((bill.get("points_staff") or {}).get("points", 0))
    return own - off * food / money(bill["subtotal"])


def settle(db, order_no: str, *, by: str = "system", now_fn=now_pkt) -> int:
    """Give (or correct) the points of a COMPLETED order. Safe to call again at any time: only a difference is written.
    Returns the points the order has given in total."""
    order = db["orders"].find_one({"_id": order_no})
    phone = member_of(order) if order else None
    if not phone or order["status"] != "COMPLETED":
        return 0
    first = "points_earned" not in order
    if first and not is_on(db):
        return 0
    before, now = int(order.get("points_earned") or 0), now_fn()
    target = points_for(_food_paid(db, order))
    if not first and target == before:
        return before
    saved = db["orders"].update_one(                         # only if nobody settled it meanwhile
        {"_id": order_no, "points_earned": {"$exists": False} if first else before}, {"$set": {"points_earned": target}})
    if saved.modified_count != 1:
        return before
    # A stamp is for food that is paid for: a voided bill takes it back, and billing the order again gives it again.
    big = money(order["subtotal_pkr"]) >= money(config.LOYALTY_BONUS_MIN_ORDER_PKR)
    had = bool(order.get("stamp", big and not first))        # orders from before the stamp card have no "stamp" field
    counts = big and target > 0
    # the member's own name: the name on an order can be somebody else's (staff add a member to a table's bill)
    own = db["customers"].find_one({"_id": phone}, {"name": 1})
    name = {"$set": {"name": own["name"], "updated_at": iso(now)}} if own else \
        {"$set": {"updated_at": iso(now)}, "$setOnInsert": {"name": (order.get("customer") or {}).get("name")}}
    account = db[ACCOUNTS].find_one_and_update(
        {"_id": phone}, {"$inc": {"points": target - before, "earned": target - before, "orders": int(counts) - int(had)}, **name},
        upsert=True, return_document=True)
    if target != before:
        _note(db, phone, EARN if first else CORRECTION, target - before, now=now, by=by, order_no=order_no)
    if counts != bool(order.get("stamp")):
        db["orders"].update_one({"_id": order_no}, {"$set": {"stamp": counts}})
    if counts != had:
        from . import rewards
        if had:
            _note(db, phone, UNSTAMP, 0, now=now, by=by, order_no=order_no)
        _full_card(db, account, int(counts) - int(had), now=now, by=by, order_no=order_no)
        # a friend's link: one stamp for both, and back again when that first order was not paid after all
        (rewards.first_order_done if counts else rewards.first_order_undone)(db, phone, order_no, by=by, now_fn=now_fn)
    return target


def stamps(account: dict | None) -> int:
    return int((account or {}).get("orders") or 0) + int((account or {}).get("extra") or 0)


def _full_card(db, account: dict, change: int, *, now: datetime, by: str, order_no=None) -> None:
    """`account` is the document as ONE stamp (change = +1 or -1) just changed it: every stamp sees its own number, so a full
    card pays once. A stamp taken back that had filled a card takes its bonus back too."""
    every, bonus = config.LOYALTY_BONUS_EVERY, config.LOYALTY_BONUS_POINTS
    if every <= 0 or bonus <= 0:
        return
    cards = stamps(account) // every - (stamps(account) - change) // every
    if cards:
        add_points(db, account["_id"], cards * bonus, kind=BONUS, now=now, by=by, order_no=order_no)


def add_points(db, phone: str, points: int, *, kind: str, now: datetime, by: str, order_no=None) -> None:
    """Points that are not earned with the food of an order: the bonus and the wheel."""
    db[ACCOUNTS].update_one({"_id": phone}, {"$inc": {"points": int(points), "earned": int(points)}}, upsert=True)
    _note(db, phone, kind, points, now=now, by=by, order_no=order_no)


def add_stamp(db, phone: str, change: int = 1, *, now: datetime, by: str) -> None:
    """One extra stamp (a friend joined, or the member came through a friend). It can fill the card like an order does.
    change = -1 takes it back."""
    account = db[ACCOUNTS].find_one_and_update({"_id": phone}, {"$inc": {"extra": change, "points": 0}, "$set": {"updated_at": iso(now)}},
                                               upsert=True, return_document=True)
    _note(db, phone, STAMP if change > 0 else UNSTAMP, 0, now=now, by=by)
    _full_card(db, account, change, now=now, by=by)


def settle_quietly(db, order_nos, *, by: str = "system", now_fn=now_pkt) -> None:
    """Points never stop a sale: a problem here is written to the log and the order or bill goes on."""
    for no in order_nos or []:
        try:
            settle(db, no, by=by, now_fn=now_fn)
        except Exception:
            log.exception("Could not settle the points of %s", no)


# ------------------------------------------------------------------ staff: a member's points on a bill
def find_member(db, phone) -> dict:
    """A member by number: {phone, name, points}. Only an app account or a number that already has points."""
    p = normalize_phone(phone)
    if not p:
        raise LoyaltyError("Type the customer's mobile number, e.g. 0300 1234567.", 422)
    account = db["customers"].find_one({"_id": p}, {"name": 1})
    doc = db[ACCOUNTS].find_one({"_id": p}, {"name": 1})
    if account is None and doc is None:
        raise LoyaltyError("No customer account with that number. The customer can make one in the app (it takes a minute).",
                           404)
    return {"phone": p, "name": (account or doc).get("name"), "points": balance(db, p)}


def bill_members(db, bill: dict) -> list:
    """The members whose orders are on this bill: [{phone, name, points}] (usually one, or none)."""
    phones = []
    for o in db["orders"].find({"_id": {"$in": bill.get("order_nos") or []}}, {"customer_account": 1, "points_phone": 1}):
        if member_of(o) and member_of(o) not in phones:
            phones.append(member_of(o))
    out = []
    for p in phones:
        name = (db["customers"].find_one({"_id": p}, {"name": 1}) or db[ACCOUNTS].find_one({"_id": p}, {"name": 1}) or {}).get("name")
        out.append({"phone": p, "name": name, "points": balance(db, p)})
    return out


def link_bill(db, bill_no: str, phone, *, by: str, now_fn=now_pkt) -> dict:
    """The guest is a member: this bill's orders that belong to nobody yet now earn points for them."""
    from . import bills
    if not is_on(db):
        raise LoyaltyError("Loyalty points are switched off.")
    member = find_member(db, phone)
    bill = bills.get_bill(db, bill_no)
    if bill["status"] == bills.VOID:
        raise LoyaltyError("This bill is void.")
    linked = 0
    for no in bill["order_nos"]:
        linked += db["orders"].update_one({"_id": no, "customer_account": {"$exists": False}, "points_phone": {"$exists": False}},
                                          {"$set": {"points_phone": member["phone"]}}).modified_count
    if not linked:
        raise LoyaltyError("The orders on this bill already belong to a customer.")
    now = now_fn()
    activity.log(db, "loyalty.linked", by=by, branch_id=bill["branch_id"], ref=bill["bill_no"], now=now,
                 detail=f"Points go to {mask_phone(member['phone'])}")
    settle_quietly(db, bill["order_nos"], by=by, now_fn=now_fn)
    return member


def usable_on_bill(db, bill: dict, phone: str) -> int:
    """At most LOYALTY_MAX_PERCENT of the food left after a discount, together with points already used at checkout. Points
    this same bill has just earned are for next time: paying with them would change what the bill earns."""
    food = money(bill["subtotal"]) - money((bill.get("discount") or {}).get("amount", 0))
    just_earned = 0
    for o in db["orders"].find({"_id": {"$in": bill["order_nos"]}, "points_earned": {"$gt": 0}}):
        if member_of(o) == phone:
            bonus = sum(int(h["points"]) for h in db[LOG].find({"order_no": o["_id"], "kind": BONUS}, {"points": 1}))
            just_earned += int(o["points_earned"]) + max(0, bonus)
    return usable(db, phone, food, already=int(bill.get("points_orders") or 0), not_these=just_earned)


def use_on_bill(db, bill_no: str, phone, points: int | None = None, *, by: str, now_fn=now_pkt) -> dict:
    """Staff use a member's points on a bill (points=None: as many as possible). Before the first payment, once per bill.
    The member's order must be on the bill, so points cannot be spent on a stranger's bill by mistake."""
    from . import bills
    bill = bills.get_bill(db, bill_no)
    p = normalize_phone(phone)
    if p not in [m["phone"] for m in bill_members(db, bill)]:
        raise LoyaltyError("Add the customer to this bill first.")
    most = usable_on_bill(db, bill, p)
    n = most if points is None else int(points)
    if is_locked(db, p):
        raise LoyaltyError("These points were earned on WhatsApp. The customer must send us a WhatsApp message first.")
    if most <= 0:
        raise LoyaltyError(f"No points can be used on this bill (from {config.LOYALTY_MIN_POINTS} points, and at most "
                           f"{config.LOYALTY_MAX_PERCENT:g}% of the food).")
    if not 1 <= n <= most:
        raise LoyaltyError(f"Between 1 and {most:,} points can be used on this bill.", 422)
    take(db, p, n)
    try:
        saved = bills.set_staff_points(db, bill_no, {"phone": p, "points": n}, by=by, now_fn=now_fn)
    except Exception:
        put_back(db, p, n)
        raise
    used(db, p, n, now=now_fn(), by=by, bill_no=bill["bill_no"])
    settle_quietly(db, bill["order_nos"], by=by, now_fn=now_fn)
    return saved


def remove_from_bill(db, bill_no: str, *, by: str, now_fn=now_pkt) -> dict:
    """Take the points staff used off the bill again (before the first payment); they return to the customer."""
    from . import bills
    old = bills.get_bill(db, bill_no).get("points_staff")
    if not old:
        raise LoyaltyError("No points were used on this bill by staff.")
    saved = bills.set_staff_points(db, bill_no, None, by=by, now_fn=now_fn)
    give_back(db, old["phone"], old["points"], now=now_fn(), by=by, bill_no=saved["bill_no"])
    settle_quietly(db, saved["order_nos"], by=by, now_fn=now_fn)
    return saved


# ------------------------------------------------------------------ what the customer sees
def rules(db) -> dict:
    """The rules in numbers, for the app's texts."""
    return {"enabled": is_on(db), "pkr_per_point": config.LOYALTY_PKR_PER_POINT, "min_points": config.LOYALTY_MIN_POINTS,
            "max_percent": config.LOYALTY_MAX_PERCENT, "bonus_every": config.LOYALTY_BONUS_EVERY,
            "bonus_points": config.LOYALTY_BONUS_POINTS, "bonus_min_order_pkr": config.LOYALTY_BONUS_MIN_ORDER_PKR}


def customer_view(db, phone: str) -> dict:
    """The points card in "Mera account": balance, the way to the next bonus, the rules and the last changes."""
    doc = db[ACCOUNTS].find_one({"_id": phone}) or {}
    every, have = config.LOYALTY_BONUS_EVERY, stamps(doc)
    locked = bool(doc.get("needs_whatsapp"))
    history = [] if locked else db[LOG].find({"phone": phone}).sort([("at", -1), ("_id", -1)]).limit(10)
    return {**rules(db), "locked": locked, "points": max(0, int(doc.get("points") or 0)),
            "orders_to_bonus": every - have % every if every > 0 else None,
            "stamps": have % every if every > 0 else 0, "cards_full": have // every if every > 0 else 0,
            "history": [{"kind": h["kind"], "points": h["points"], "order_no": h.get("order_no"), "bill_no": h.get("bill_no"),
                         "at": h["at"]} for h in history]}


def order_view(db, order: dict) -> dict | None:
    """The points part of the tracking screen: {used, earned} or None."""
    n, got = int((order.get("points") or {}).get("used") or 0), order.get("points_earned")
    if not n and got is None:
        return None
    bonus = db[LOG].find_one({"order_no": order["order_no"], "kind": BONUS}, {"points": 1}) if got is not None else None
    return {"used": n, "earned": got, "bonus": bonus["points"] if bonus else 0}


def forget(db, phone: str) -> None:
    """The account was deleted: its points and history go too."""
    db[ACCOUNTS].delete_one({"_id": phone})
    db[LOG].delete_many({"phone": phone})
    db["orders"].update_many({"points_phone": phone}, {"$unset": {"points_phone": ""}})


# ------------------------------------------------------------------ what staff see (the Loyalty screen)
def overview(db, days: int = 30, now_fn=now_pkt) -> dict:
    """Points in customers' hands now, and what was given and used in the last `days` days."""
    from datetime import timedelta
    since = iso(now_fn() - timedelta(days=int(days)))
    given = spent = bonus = 0
    for h in db[LOG].find({"at": {"$gte": since}}, {"kind": 1, "points": 1}):
        if h["kind"] in (USE, BACK):
            spent -= h["points"]
        else:
            given += h["points"]
            bonus += h["points"] if h["kind"] == BONUS else 0
    accounts = list(db[ACCOUNTS].find({}, {"points": 1}))
    return {"members": len(accounts), "owed": sum(max(0, int(a.get("points") or 0)) for a in accounts),
            "given": given, "used": spent, "bonus": bonus}


def top_members(db, limit: int = 50) -> list:
    return [{"phone": mask_phone(d["_id"]), "name": d.get("name"), "points": int(d.get("points") or 0),
             "earned": int(d.get("earned") or 0), "used": int(d.get("used") or 0), "orders": int(d.get("orders") or 0)}
            for d in db[ACCOUNTS].find().sort("points", -1).limit(limit)]


def history(db, phone: str, limit: int = 50) -> list:
    return list(db[LOG].find({"phone": phone}, {"_id": 0}).sort([("at", -1), ("_id", -1)]).limit(limit))
