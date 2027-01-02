"""
What each button of the staff dashboard does. One small function per button: (Ctx) -> {"message": "..."}; c.q holds what the
form sent. ACTIONS at the bottom connects the name in the address to the function and its permission.

Every function that gets a number (an order, a bill ...) first checks that it belongs to the branch in the address: a person
who may only work at one branch can never change the other one.
"""
import base64
from datetime import timedelta

from chatbot.catalog import Catalog

from .. import table_access as tac
from .. import activity, assistant as ast, attendance as att, banners as bnr, bills as bil, charges as chg, complaints as cmp, config, customers as cus, days as dys, deals as dls, delivery as dlv
from .. import hours as hrs, inventory as inv, livechat as lch, loyalty as loy, marketing as mkt, menu_admin as mad
from .. import menu_settings as mnu
from .. import orders as svc, pairings as prs, print_settings as pst, raast as rst, reports as rpt, rooms as rms
from .. import reservations as rsv, riders as rdr
from .. import staff as stf, tickets as tkt
from . import DashError
from .. import giftcards as gft, schedule as sch, suppliers as sup
from .. import expenses as exp, payroll as prl, promos as prm, taxinvoice as txi
from .. import hub as hbs, rewards as rwd, suggestions as sgs
from .screens import Ctx, _lead_rows, may_cancel

LOGO_MAX_BYTES = 2_000_000


# ---------------------------------------------------------------- small helpers
def _mine(c: Ctx, doc: dict | None, what: str) -> dict:
    if not doc or doc.get("branch_id") != c.branch_id:
        raise DashError(f"This branch has no such {what}.", 404)
    return doc


def _order(c: Ctx) -> dict:
    return _mine(c, svc.get_order(c.db, c.q.get("order_no")), "order")


def _bill(c: Ctx) -> dict:
    return _mine(c, bil.get_bill(c.db, c.q.get("bill_no")), "bill")


def _po(c: Ctx) -> dict:
    return _mine(c, inv.get_po(c.db, c.q.get("po_no")), "purchase order")


def _count(c: Ctx) -> dict:
    return _mine(c, inv.get_count(c.db, c.q.get("count_no")), "stock count")


def _reason(c: Ctx) -> str | None:
    """'Other' + 'no gas' -> 'Other: no gas'."""
    choice, extra = str(c.q.get("reason") or "").strip(), str(c.q.get("detail") or "").strip()
    return (f"{choice}: {extra}" if choice and extra else choice or extra) or None


def _approval(c: Ctx, permission: str):
    """The logged-in person if they may approve, else the manager's username + PIN typed on the form."""
    return stf.approve(c.db, permission, user=c.me, username=c.q.get("manager"), pin=c.q.get("manager_pin"))


def _maybe_approval(c: Ctx, permission: str):
    """Small wastage needs nobody; big wastage is refused by the inventory rules when this is empty."""
    return _approval(c, permission) if c.may(permission) or c.q.get("manager") else None


def _need(c: Ctx, *permissions: str) -> None:
    if not c.may(*permissions):
        raise DashError("Your role cannot do this.", 403)


def _print(texts: list, title: str, paper: int) -> dict:
    return {"html": tkt.page(texts, paper_mm=paper, title=title, auto_print=False)}


# ---------------------------------------------------------------- orders
def order_status(c: Ctx) -> dict:
    o, new = _order(c), str(c.q.get("status") or "")
    if not (new == svc.CANCELLED and may_cancel(c, o)):
        stf.require(c.db, c.me, stf.order_status_permission(o["status"], new), c.branch_id)
    svc.change_status(c.db, o["order_no"], new, by=c.by, reason=_reason(c), phone_confirmed=bool(c.q.get("called")),
                      cooked=bool(c.q.get("cooked")))
    return {"message": f"{o['order_no']}: {new.replace('_', ' ').lower()}."}


def order_new(c: Ctx) -> dict:
    """An order staff take themselves: at the counter, on the phone or at a table. It goes straight to the kitchen (they
    already spoke to the guest). `key` makes a second press of the button give the same order back."""
    q, kind = c.q, str(c.q.get("type") or "")
    panda = kind == "foodpanda"
    walk_in = kind == "takeaway" or panda
    key = str(q.get("key") or "")[:60]
    o = svc.create_order(
        c.db, source="staff", by=c.by, client_key=f"staff:{c.branch_id}:{key}" if key else None, branch=c.branch_id,
        order_type="pickup" if walk_in else kind, walk_in=walk_in, customer_name=q.get("name"), phone=q.get("phone") or None,
        address=q.get("address"), landmark=q.get("landmark"), delivery_instructions=q.get("instructions"), area=q.get("area") or None,
        table_no=q.get("table_no"), pickup_time=q.get("pickup_time") or None, payment=q.get("payment") or None,
        note=q.get("note"), items=q.get("items") or [], foodpanda_no=str(q.get("foodpanda_no") or "") if panda else None)
    no, sent = o["order_no"], o["status"] != svc.PENDING
    if not sent and dys.ready_for_orders(c.db, c.branch_id):
        svc.change_status(c.db, no, svc.CONFIRMED, by=c.by)
        sent = True
    done = {"order_no": no, "message": f"{no}: PKR {o['total_pkr']:,}. " + (
        "The kitchen has it." if sent else "It waits on the order board until the day is started.")}
    if q.get("pay") and not panda and c.may("bills.manage"):
        done["bill_no"] = o.get("bill_no") or bil.create_bill(c.db, order_nos=[no], by=c.by)["bill_no"]
    return done


def order_transfer(c: Ctx) -> dict:
    o = _order(c)
    svc.confirm_transfer(c.db, o["order_no"], by=c.by)
    return {"message": f"{o['order_no']}: online transfer received."}


def order_rider(c: Ctx) -> dict:
    o = rdr.assign(c.db, _order(c)["order_no"], c.q.get("phone") or None, by=c.by)
    return {"message": f"{o['order_no']}: " + (f"{o['rider']['name']} is the rider." if o.get("rider") else "no rider now.")}


def order_print(c: Ctx) -> dict:
    o, s = _order(c), pst.get(c.db, c.branch_id)
    names, station = pst.station_names(s), c.q.get("station")
    station = station if len(names) > 1 and station in names else None
    again = bool(o.get("kitchen_printed_at"))
    tkt.claim_kitchen_print(c.db, o["order_no"], by=c.by, station=station)
    texts = tkt.kitchen_tickets(c.db, o, s, station=station, reprint=again)
    if not texts:
        return {"message": f"{o['order_no']} has nothing for the {station} station."}
    return {"print": _print(texts, o["order_no"], s["paper_mm"])}


def auto_print(c: Ctx) -> dict:
    """Auto-print: every new ticket once; when several screens ask, one of them gets it."""
    s = pst.get(c.db, c.branch_id)
    names, station = pst.station_names(s), c.q.get("station")
    station = station if len(names) > 1 and station in names else None
    texts, title = [], "Print"
    for o in tkt.to_print(c.db, c.branch_id, station=station, settings=s):
        if tkt.claim_kitchen_print(c.db, o["order_no"], by=c.by, station=station):
            texts += tkt.kitchen_tickets(c.db, o, s, station=station)
            title = o["order_no"]
    return {"print": _print(texts, title, s["paper_mm"])} if texts else {}


def rider_hand_in(c: Ctx) -> dict:
    phone, chosen, counted = c.q.get("phone"), c.q.get("order_nos") or [], c.q.get("counted")
    if counted in (None, ""):
        raise DashError("Count the cash and type the amount first.")
    owed = sum(o["amount"] for r in rdr.outstanding(c.db, c.branch_id) if r["phone"] == phone
               for o in r["orders"] if o["order_no"] in chosen)
    d = rdr.hand_in(c.db, branch_id=c.branch_id, phone=phone, order_nos=chosen, counted=counted, note=c.q.get("note"),
                    approved_by=_approval(c, "cash_out.approve") if float(counted) < owed else None, by=c.by)
    return {"message": f"{d['name']}: PKR {d['counted']:,} received for {len(d['order_nos'])} orders."
            + (f" Difference PKR {d['difference']:,}." if d["difference"] else " Exact.")}


def rider_card(c: Ctx) -> dict:
    no = _order(c)["order_no"]
    rdr.confirm_card(c.db, no, reference=c.q.get("reference"), by=c.by)
    return {"message": f"{no}: payment recorded."}


def _rider_branches(c: Ctx, wanted) -> list:
    wanted, mine = list(wanted or []), c.my_branches()
    if any(b not in mine for b in wanted):
        raise DashError("Your account is not set up for that branch.", 403)
    return wanted


def rider_add(c: Ctx) -> dict:
    r = rdr.add(c.db, name=c.q.get("name"), phone=c.q.get("phone"), pin=c.q.get("pin"),
                branch_ids=_rider_branches(c, c.q.get("branch_ids")), by=c.by)
    return {"message": f"{r['name']} added. They log in with {r['phone_text']} (or their name) and the PIN you set."}


def rider_save(c: Ctx) -> dict:
    phone, mine = c.q.get("phone"), c.my_branches()
    old = next((r for r in rdr.list_riders(c.db, active_only=False) if r["phone"] == phone), None)
    if not old or not set(old["branch_ids"]) & set(mine):
        raise DashError("Rider not found.", 404)
    keep = [b for b in old["branch_ids"] if b not in mine]                # branches this person cannot see stay as they are
    r = rdr.update(c.db, phone, name=c.q.get("name"), branch_ids=_rider_branches(c, c.q.get("branch_ids")) + keep,
                   active=c.q.get("active"), new_pin=c.q.get("pin") or None, by=c.by)
    return {"message": f"{r['name']} saved."}


# ---------------------------------------------------------------- tables and bookings
def _tables(nos: list) -> str:
    return ", ".join(f"Table {n}" for n in nos)


def walk_in(c: Ctx) -> dict:
    r = rsv.seat_walk_in(c.db, branch=c.branch_id, party_size=c.q.get("party") or 2, guest_name=c.q.get("name") or None,
                         table_nos=c.q.get("tables") or None, by=c.by)
    return {"message": f"Walk-in seated at {_tables(r['table_nos'])}. {_pins(c, r)}"}


def _pins(c: Ctx, r: dict) -> str:
    """What the waiter tells the guests, so they can order from their phones."""
    pins = [f"{no}: {tac.get(c.db, c.branch_id, no)['pin']}" for no in r["table_nos"]]
    return f"Table PIN: {pins[0].split(': ')[1]}." if len(pins) == 1 else f"Table PINs: {', '.join(pins)}."


def table_new_pin(c: Ctx) -> dict:
    a = tac.new_pin(c.db, c.branch_id, int(c.q["table_no"]), by=c.by, why="changed by staff")
    return {"message": f"Table {a['table_no']} has a new PIN: {a['pin']}. The old one no longer works."}


def table_done(c: Ctx) -> dict:
    r = tac.done(c.db, c.branch_id, c.q.get("id"), by=c.by)
    return {"message": f"Table {r['table_no']}: done."}


def booking_create(c: Ctx) -> dict:
    r = rsv.create_reservation(c.db, branch=c.branch_id, date=c.q.get("date"), time=c.q.get("time"),
                               party_size=c.q.get("party") or 2, guest_name=c.q.get("name"), phone=c.q.get("phone"),
                               note=c.q.get("note") or None, table_nos=c.q.get("tables") or None, staff=True, source="staff", by=c.by)
    return {"message": f"Booked {r['reservation_no']}: {r['date']} {r['time']}, {_tables(r['table_nos'])}."}


def booking_status(c: Ctx) -> dict:
    no, new = c.q.get("reservation_no"), str(c.q.get("status") or "")
    _mine(c, rsv.get_reservation(c.db, no), "booking")
    stf.require(c.db, c.me, stf.RESERVATION_STATUS_PERMISSION.get(new, "reservations.manage"), c.branch_id)
    r = rsv.change_status(c.db, no, new, by=c.by, reason=_reason(c))
    return {"message": f"{no}: {new.replace('_', ' ').lower()}." + (f" {_pins(c, r)}" if new == rsv.SEATED else "")}


def booking_allow(c: Ctx) -> dict:
    phone = str(c.q.get("phone") or "")
    if phone not in {r["phone"] for r in rsv.blocked_numbers(c.db, c.branch_id)}:
        raise DashError("This number is not blocked (any more).")
    rsv.allow_online_booking(c.db, phone, branch_id=c.branch_id, by=c.by)
    return {"message": f"{phone} can book online again."}


# ---------------------------------------------------------------- bills
def bill_create(c: Ctx) -> dict:
    if c.q.get("reservation_no"):
        _mine(c, rsv.get_reservation(c.db, c.q["reservation_no"]), "booking")
        b = bil.create_bill(c.db, reservation_no=c.q["reservation_no"], by=c.by)
    elif c.q.get("order_nos"):                                        # all orders of one table
        orders = [svc.get_order(c.db, no) for no in list(c.q["order_nos"])[:50]]
        for o in orders:
            _mine(c, o, "order")
        b = bil.create_bill(c.db, order_nos=[o["order_no"] for o in orders], by=c.by)
    else:
        b = bil.create_bill(c.db, order_nos=[_order(c)["order_no"]], by=c.by)
    return {"message": f"Bill {b['bill_no']} made: PKR {b['total']:,}.", "bill_no": b["bill_no"]}


def bill_discount(c: Ctx) -> dict:
    no = _bill(c)["bill_no"]
    if c.q.get("remove"):
        bil.apply_discount(c.db, no, kind="none", by=c.by)
        return {"message": f"{no}: discount removed."}
    bil.apply_discount(c.db, no, kind=c.q.get("kind") or "percent", value=c.q.get("value"), reason=_reason(c),
                       approved_by=_approval(c, "discounts.approve"), by=c.by)
    return {"message": f"{no}: discount applied."}


def bill_pay(c: Ctx) -> dict:
    no, method = _bill(c)["bill_no"], c.q.get("method") or "cash"
    b = bil.record_payment(c.db, no, method=method, amount=c.q.get("amount"), tip=c.q.get("tip") or 0,
                           received=c.q.get("received") if method == "cash" else None,
                           reference=c.q.get("reference") if method != "cash" else None, by=c.by)
    last, paid = b["payments"][-1], b["status"] == bil.PAID
    change = f" Change: PKR {last['change']:,}." if method == "cash" and last.get("change") else ""
    done = {"message": f"{no}: PKR {last['amount']:,} by {bil.METHODS[method]} taken.{change} "
                       + ("The bill is fully paid." if paid else f"Still to pay: PKR {b['balance']:,}."), "paid": paid}
    s = pst.get(c.db, c.branch_id)
    if s["auto_print_bill"] and paid or c.q.get("print"):             # "print" = the button "Take ... and print"
        done["print"] = _print(tkt.bill_tickets(b, s, rst.for_bill(c.db, b)), no, s["paper_mm"])
    return done


def bill_charge(c: Ctx) -> dict:
    """An extra charge the cashier chose for this bill (app/charges.py)."""
    no, q = _bill(c)["bill_no"], c.q
    if q.get("remove"):
        b = chg.remove(c.db, no, str(q["remove"]), by=c.by, approved_by=_approval(c, "discounts.approve") if chg.is_room(q["remove"]) else None)
        return {"message": f"{no}: charge removed. To pay: PKR {b['balance']:,}."}
    b = chg.add(c.db, no, ready_id=q.get("id") or None, label=q.get("label"), value=q.get("value"), by=c.by)
    return {"message": f"{no}: {b['charges'][-1]['label']} added. To pay: PKR {b['balance']:,}."}


def bill_code(c: Ctx) -> dict:
    no, typed = _bill(c)["bill_no"], str(c.q.get("phone") or "")
    phone = svc.normalize_phone(typed) if typed else None
    if typed and not phone:
        raise DashError("Type a mobile number such as 0300 1234567.")
    b = prm.use_on_bill(c.db, no, c.q.get("code"), phone=phone, by=c.by)
    return {"message": f"{no}: {b['discount']['reason'].lower()} gives PKR {b['discount']['amount']:,} off."}


def promo_save(c: Ctx) -> dict:
    q, own = c.q, c.me.get("branch_ids")
    old = c.db[prm.CODES].find_one({"_id": prm.clean_code(q.get("code"))}) if not q.get("new") else None
    if own and old and not (old["branch_ids"] and set(old["branch_ids"]) <= set(own)):
        raise DashError("This code counts at every branch: only somebody who works at all branches may change it.", 403)
    where = [] if q.get("everywhere") and not own else old["branch_ids"] if old and old["branch_ids"] and own else [c.branch_id]
    d = prm.save(c.db, **{k: q.get(k) for k in ("code", "kind", "value", "most", "min_order", "start", "until", "max_uses", "types")},
                 once=bool(q.get("once")), on=bool(q.get("on")), branch_ids=where, new=bool(q.get("new")), by=c.by)
    return {"message": f"{d['_id']} saved: {prm.text(d)}."}


# ---------------------------------------------------------------- expenses and salaries
def _drawer(c: Ctx, paid_from):
    return _approval(c, "cash_out.approve") if paid_from == "drawer" else None


def expense_add(c: Ctx) -> dict:
    q = c.q
    e = exp.add(c.db, branch_id=c.branch_id, **{k: q.get(k) for k in ("category", "amount", "date", "paid_from", "payee", "note", "monthly")},
                client_key=q.get("key"), approved_by=_drawer(c, q.get("paid_from")), by=c.by)
    return {"message": f"{e['category']}: PKR {e['amount']:,} written down."}


def expense_cancel(c: Ctx) -> dict:
    e = exp.cancel(c.db, c.q.get("expense_no"), branch_id=c.branch_id, reason=c.q.get("reason"), by=c.by)
    return {"message": f"{e['expense_no']} cancelled."}


# ---------------------------------------------------------------- suppliers, schedule, gift cards
def supplier_add(c: Ctx) -> dict:
    q = c.q
    e = sup.add(c.db, branch_id=c.branch_id, **{k: q.get(k) for k in ("supplier_id", "kind", "amount", "date", "paid_from", "note")}, client_key=q.get("key"),
                approved_by=_drawer(c, q.get("paid_from") if q.get("kind") == sup.PAY else None), by=c.by)
    return {"message": f"{e['supplier_name']}: {sup.KINDS[e['kind']].lower()} of PKR {e['amount']:,} written down."}


def supplier_cancel(c: Ctx) -> dict:
    e = sup.cancel(c.db, c.q.get("entry_no"), branch_id=c.branch_id, reason=c.q.get("reason"), by=c.by)
    return {"message": f"{e['_id']} cancelled."}


def supplier_days(c: Ctx) -> dict:
    s = sup.set_days(c.db, c.q.get("supplier_id"), c.q.get("days"), branch_id=c.branch_id, by=c.by)
    return {"message": f"{s['name']}: " + (f"pay within {s['days']} days." if s["days"] else "cash on delivery.")}


def supplier_assign(c: Ctx) -> dict:
    s = sup.assign(c.db, c.q.get("delivery_no"), c.q.get("supplier_id"), branch_id=c.branch_id, by=c.by)
    return {"message": f"This delivery is from {s['supplier_name']} now."}


def schedule_save(c: Ctx) -> dict:
    q = c.q
    sch.save(c.db, branch_id=c.branch_id, username=q.get("username"), date=q.get("date"), slots=q.get("slots") or [], off=bool(q.get("off")), note=q.get("note"), by=c.by)
    return {"message": "Schedule saved."}


def schedule_shifts(c: Ctx) -> dict:
    sch.save_shifts(c.db, c.branch_id, c.q.get("shifts") or [], by=c.by)
    return {"message": "Shifts saved. Days that are already planned stay as they are."}


def schedule_copy(c: Ctx) -> dict:
    r = sch.copy_week(c.db, c.branch_id, c.q.get("start"), by=c.by)
    if not r["copied"]:
        return {"message": "Nothing to copy: the week before is empty, or this week is already planned."}
    return {"message": f"{r['copied']} days copied from the week before." + (f" {r['skipped']} did not fit." if r["skipped"] else "")}


def _gift_card(card: dict) -> dict:
    """What the person at the counter gets once: the code, the text for WhatsApp and the card to print."""
    return {"card": {**gft.public(card), "code": card["code"]}, "text": gft.share_text(card)}


def gift_sell(c: Ctx) -> dict:
    q = c.q
    card = gft.sell(c.db, branch_id=c.branch_id, **{k: q.get(k) for k in ("value", "method", "reference", "buyer", "for_name", "message")}, client_key=q.get("key"), by=c.by)
    return {"message": f"Gift card {card['_id']} of PKR {card['value']:,} is ready.", **_gift_card(card)}


def gift_check(c: Ctx) -> dict:
    card = gft.find(c.db, c.q.get("code"))
    return {"message": f"{card['_id']}: PKR {card['balance']:,} left of PKR {card['value']:,}."}


def gift_code(c: Ctx) -> dict:
    card = gft.new_code(c.db, c.q.get("card_no"), branch_id=c.branch_id, approved_by=_approval(c, "cash_out.approve"), by=c.by)
    return {"message": f"{card['_id']} has a new code. The old one does not work any more.", **_gift_card(card)}


def gift_cancel(c: Ctx) -> dict:
    card = gft.cancel(c.db, c.q.get("card_no"), branch_id=c.branch_id, reason=c.q.get("reason"), approved_by=_approval(c, "cash_out.approve"), by=c.by)
    return {"message": f"{card['_id']} cancelled. " + (f"Give PKR {card['value']:,} cash back to the guest." if card["method"] == "cash" else "Send the money back the way it came.")}


def bill_gift(c: Ctx) -> dict:
    no = _bill(c)["bill_no"]
    b = gft.pay(c.db, no, c.q.get("code"), amount=c.q.get("amount"), by=c.by)
    paid = b["status"] == bil.PAID
    done = {"message": f"{no}: PKR {b['payments'][-1]['amount']:,} taken from the gift card. " + ("The bill is fully paid." if paid else f"Still to pay: PKR {b['balance']:,}."), "paid": paid}
    s = pst.get(c.db, c.branch_id)
    if s["auto_print_bill"] and paid:
        done["print"] = _print(tkt.bill_tickets(b, s, rst.for_bill(c.db, b)), no, s["paper_mm"])
    return done


def _my_staff(c: Ctx) -> str:
    """People limited to some branches only see and pay the staff of those branches."""
    name = str(c.q.get("username") or "")
    if c.me.get("branch_ids") and name not in {u["_id"] for u in att._people(c.db, c.branch_id)}:
        raise DashError("This person does not work at this branch.", 403)
    return name


def salary_set(c: Ctx) -> dict:
    prl.set_pay(c.db, _my_staff(c), kind=c.q.get("kind"), amount=c.q.get("amount"), by=c.by)
    return {"message": "Pay saved. Months that are already paid stay as they were."}


def salary_entry(c: Ctx) -> dict:
    q = c.q
    if q.get("remove"):
        e = c.db[prl.ENTRIES].find_one({"_id": str(q["remove"])}) or {}
        c.q["username"] = e.get("username")
        _my_staff(c)
        prl.cancel_entry(c.db, q["remove"], by=c.by)
        return {"message": "Removed."}
    e = prl.add_entry(c.db, _my_staff(c), **{k: q.get(k) for k in ("month", "kind", "amount", "note", "paid_from")}, branch_id=c.branch_id,
                      approved_by=_drawer(c, q.get("paid_from") if q.get("kind") == "advance" else None), by=c.by)
    return {"message": f"{e['name']}: {prl.KINDS[e['kind']].lower()} of PKR {e['amount']:,} added."}


def salary_pay(c: Ctx) -> dict:
    q = c.q
    s = prl.pay_out(c.db, _my_staff(c), **{k: q.get(k) for k in ("month", "absent_deduction", "paid_from", "expected", "note")}, branch_id=c.branch_id,
                    approved_by=_drawer(c, q.get("paid_from")), by=c.by)
    return {"message": f"{s['name']}: PKR {s['net']:,} paid for {s['month']}."}


def salary_cancel(c: Ctx) -> dict:
    s = prl.cancel_slip(c.db, _my_staff(c), c.q.get("month"), reason=c.q.get("reason"), by=c.by)
    return {"message": f"{s['name']}: the payment of {s['month']} is cancelled."}


def tax_save(c: Ctx) -> dict:
    s = txi.save(c.db, c.branch_id, **{k: c.q.get(k) for k in ("mode", "pos_id", "name", "ntn", "rate_cash", "rate_card")}, by=c.by)
    return {"message": f"Tax invoices: {txi.MODES[s['mode']]}."}


def tax_test(c: Ctx) -> dict:
    t = txi.send_test(c.db, c.branch_id, str(c.q.get("bill_no") or ""), by=c.by)
    return {"message": f"SRB accepted the test: {t['srb_no']}." if t["ok"] else f"SRB refused the test: {t['message']}"}


def bill_whatsapp(c: Ctx) -> dict:
    """Staff opened WhatsApp with this bill. Only noted: whether they pressed Send there, nobody can know."""
    no, phone = _bill(c)["bill_no"], svc.normalize_phone(c.q.get("phone"))
    if not phone:
        raise DashError("Type a mobile number such as 0300 1234567.")
    activity.log(c.db, "bill.whatsapp", by=c.by, branch_id=c.branch_id, ref=no, detail=f"to {svc.mask_phone(phone)}")
    return {}


def rooms_save(c: Ctx) -> dict:
    rooms = rms.save(c.db, c.branch_id, [r for r in c.q.get("rooms") or [] if isinstance(r, dict)], by=c.by)
    return {"message": "Room prices saved. They count for new orders." if rooms else "No room has its own price now."}


def charges_save(c: Ctx) -> dict:
    s = chg.save(c.db, c.branch_id, [r for r in c.q.get("charges") or [] if isinstance(r, dict)], by=c.by)
    return {"message": f"{len(s['charges'])} ready charges saved for this branch."}


# ---------------------------------------------------------------- attendance
def attendance_in(c: Ctx) -> dict:
    _need_login(c)
    r = att.check_in(c.db, c.me, c.branch_id)
    return {"message": f"Checked in at {r['since'][11:16]} in {c.my_branches()[c.branch_id]}."}


def attendance_out(c: Ctx) -> dict:
    _need_login(c)
    worked = att.check_out(c.db, c.me)["worked"]
    return {"message": f"Checked out. You worked {worked // 60} h {worked % 60:02d} min."}


def _need_login(c: Ctx) -> None:
    if not c.me.get("username"):
        raise DashError("Log in with your own username first.", 403)


def attendance_correct(c: Ctx) -> dict:
    q = c.q
    d = att.correct(c.db, branch_id=c.branch_id, username=str(q.get("username") or ""), date=q.get("date"), status=str(q.get("status") or ""),
                    stays=[s for s in q.get("stays") or [] if isinstance(s, dict)], note=q.get("note"), version=q.get("version") or 0, by=c.by)
    return {"message": f"{d['name']}: {att.STATUSES[d['status']].lower()} saved."}


def bill_void(c: Ctx) -> dict:
    no = _bill(c)["bill_no"]
    b = bil.void_bill(c.db, no, reason=_reason(c), approved_by=_approval(c, "voids.approve"), by=c.by)
    back = sum(r["amount"] + r.get("tip", 0) for r in b.get("refunds", []))
    return {"message": f"{no} is void." + (f" Refund PKR {back:,} to the customer." if back else "")}


def bill_credit(c: Ctx) -> dict:
    b = cmp.apply_credit(c.db, _bill(c)["bill_no"], c.q.get("credit_id"), by=c.by)
    return {"message": f"Complaint credit applied: PKR {b['discount']['amount']:,} off. To pay: PKR {b['balance']:,}."}


def bill_points(c: Ctx) -> dict:
    no, what = _bill(c)["bill_no"], c.q.get("what")
    if what == "add":                                       # a scanned stamp card, or the number typed
        phone = rwd.phone_of_code(c.db, c.q["code"]) if c.q.get("code") else c.q.get("phone")
        m = loy.link_bill(c.db, no, phone, by=c.by)
        done = loy.customer_view(c.db, m["phone"])
        card = f" Stamp card: {done['stamps']} of {done['bonus_every']}." if done["bonus_every"] > 0 else ""
        return {"message": f"{m['name'] or 'Customer'} added to {no}: this bill earns points.{card} Balance: {done['points']:,}."}
    if what == "use":
        b = loy.use_on_bill(c.db, no, c.q.get("phone"), int(c.q.get("points") or 0), by=c.by)
        return {"message": f"{b['points_staff']['points']:,} points used on {no}. To pay: PKR {b['balance']:,}."}
    loy.remove_from_bill(c.db, no, by=c.by)
    return {"message": f"{no}: the points went back to the customer."}


def bill_print(c: Ctx) -> dict:
    b, s = _bill(c), pst.get(c.db, c.branch_id)
    return {"print": _print(tkt.bill_tickets(b, s, rst.for_bill(c.db, b)), b["bill_no"], s["paper_mm"])}


# ---------------------------------------------------------------- the day
def day_start(c: Ctx) -> dict:
    d = dys.start_day(c.db, branch=c.branch_id, opening_float=c.q.get("opening_float") or 0, by=c.by)
    return {"message": f"Day {d['day_no']} started with PKR {d['opening_float']:,} in the drawer."}


def day_move(c: Ctx) -> dict:
    kind = "OUT" if c.q.get("kind") == "OUT" else "IN"
    dys.add_cash_move(c.db, branch_id=c.branch_id, kind=kind, amount=c.q.get("amount"), reason=c.q.get("reason"),
                      approved_by=_approval(c, "cash_out.approve") if kind == "OUT" else None, by=c.by)
    return {"message": f"Cash {kind.lower()} recorded."}


def day_close(c: Ctx) -> dict:
    d = dys.close_day(c.db, branch_id=c.branch_id, counted_cash=c.q.get("counted"), float_left=c.q.get("float_left"),
                      note=c.q.get("note"), notes=c.q.get("notes"), by=c.by)
    return {"message": f"Day {d['day_no']} closed. Over/short: PKR {d['over_short']:,}. To bank: PKR {d['to_bank']:,}."}


# ---------------------------------------------------------------- stock
def stock_waste(c: Ctx) -> dict:
    m = inv.record_wastage(c.db, branch=c.branch_id, ingredient_id=c.q.get("ingredient_id"), quantity=c.q.get("quantity"),
                           reason=c.q.get("reason"), detail=c.q.get("detail"), by=c.by,
                           approved_by=_maybe_approval(c, "inventory.approve"))
    return {"message": f"Wastage recorded: {m['qty_signed']} {m['unit'] or ''}, PKR {-m['value_pkr']:,}."}


def stock_adjust(c: Ctx) -> dict:
    m = inv.adjust_stock(c.db, branch=c.branch_id, ingredient_id=c.q.get("ingredient_id"), change=c.q.get("change"),
                         reason=c.q.get("reason"), detail=c.q.get("detail"), by=c.by,
                         approved_by=_maybe_approval(c, "inventory.approve"))
    return {"message": f"Stock corrected: {m['qty_signed']:+} {m['unit'] or ''}."}


def po_auto(c: Ctx) -> dict:
    made = inv.create_pos_from_suggestions(c.db, branch=c.branch_id, by=c.by)
    return {"message": f"Draft purchase orders made: {', '.join(p['po_no'] for p in made)}. Check and approve them."}


def po_save(c: Ctx) -> dict:
    no = _po(c)["po_no"]
    inv.update_po_lines(c.db, no, lines=[ln for ln in c.q.get("lines") or [] if float(ln.get("qty") or 0) > 0], by=c.by)
    return {"message": f"{no} saved."}


def po_step(c: Ctx) -> dict:
    no, step = _po(c)["po_no"], c.q.get("step")
    if step == "approve":
        inv.approve_po(c.db, no, approved_by=_approval(c, "purchasing.approve"), by=c.by)
        return {"message": f"{no} approved. Send it to the supplier, then mark it as sent."}
    if step == "send":
        inv.send_po(c.db, no, by=c.by)
        return {"message": f"{no} marked as sent."}
    if step == "close":
        p = inv.close_po(c.db, no, reason=c.q.get("reason"), by=c.by)
        return {"message": f"{no}: {p['status_text'].lower()}."}
    raise DashError("Unknown step.", 422)


def po_receive(c: Ctx) -> dict:
    no = _po(c)["po_no"]
    got = inv.receive_po(c.db, no, lines=c.q.get("lines") or [], note=c.q.get("note"), by=c.by)
    return {"message": f"Delivery {got['delivery']['delivery_no']} booked (PKR {got['delivery']['total_value']:,}). "
                       f"{no} is now {got['po']['status_text'].lower()}."}


def delivery_book(c: Ctx) -> dict:
    d = inv.receive_delivery(c.db, branch=c.branch_id, lines=[ln for ln in c.q.get("lines") or [] if float(ln.get("qty") or 0) > 0],
                             supplier_id=c.q.get("supplier_id") or None, note=c.q.get("note"), by=c.by)
    return {"message": f"Delivery {d['delivery_no']} booked: {len(d['lines'])} items, PKR {d['total_value']:,}."}


def count_start(c: Ctx) -> dict:
    x = inv.start_count(c.db, branch=c.branch_id, category=c.q.get("category") or None, by=c.by)
    return {"message": f"{x['count_no']} started: count {len(x['lines'])} items."}


def count_save(c: Ctx) -> dict:
    x = inv.enter_counts(c.db, _count(c)["count_no"], c.q.get("counts") or {}, by=c.by)
    return {"message": f"Saved. {x['counted_lines']} of {len(x['lines'])} items counted."}


def count_finish(c: Ctx) -> dict:
    x = inv.finish_count(c.db, _count(c)["count_no"], approved_by=_approval(c, "inventory.approve"), by=c.by)
    return {"message": f"{x['count_no']} approved: stock updated, net PKR {x['net_value']:,}."}


def count_cancel(c: Ctx) -> dict:
    no = _count(c)["count_no"]
    inv.cancel_count(c.db, no, by=c.by)
    return {"message": f"{no} cancelled. Stock was not changed."}


# ---------------------------------------------------------------- customers
def chat_reply(c: Ctx) -> dict:
    lch.staff_reply(c.db, _chat(c), c.q.get("text"), staff_name=c.by)
    return {}


def chat_back(c: Ctx) -> dict:
    lch.hand_back(c.db, _chat(c), by=c.by)
    return {"message": "Chat handed back to the assistant."}


def _chat(c: Ctx) -> str:
    sid = str(c.q.get("sid") or "")
    if not any(x["sid"] == sid for x in lch.open_chats(c.db, c.branch_id)):
        raise DashError("This chat is no longer open.", 404)
    return sid


def _complaint(c: Ctx) -> str:
    return _mine(c, cmp.get(c.db, c.q.get("complaint_no")), "complaint")["complaint_no"]


def complaint_note(c: Ctx) -> dict:
    cmp.add_note(c.db, _complaint(c), c.q.get("text"), by=c.by)
    return {"message": "Note added."}


def complaint_resolve(c: Ctx) -> dict:
    credit = float(c.q.get("credit") or 0)
    x = cmp.resolve(c.db, _complaint(c), message=c.q.get("message"), credit_pkr=credit,
                    approver=_approval(c, "discounts.approve") if credit else None, by=c.by)
    got = x["resolution"].get("credit_pkr")
    return {"message": f"{x['complaint_no']} resolved" + (f" with PKR {got:,} off the next order." if got else ".")}


def ratings_public(c: Ctx) -> dict:
    on = mnu.set_show_ratings(c.db, bool(c.q.get("on")), by=c.by)
    return {"message": f"Dish stars are now {'shown to' if on else 'hidden from'} customers."}


def loyalty_on(c: Ctx) -> dict:
    on = loy.set_on(c.db, bool(c.q.get("on")), by=c.by)
    return {"message": "Points are on: customers earn and use them." if on else
            "Points are off. Nobody earns or uses points; the balances are kept."}


def loyalty_extra(c: Ctx) -> dict:
    what, on = c.q.get("what"), rwd.switch(c.db, c.q.get("what"), bool(c.q.get("on")), by=c.by)
    return {"message": ("Refer a friend is " if what == "referral" else "The wheel is ") + ("on." if on else "off.")}


def suggestion_done(c: Ctx) -> dict:
    sgs.done(c.db, c.q.get("id"), c.branch_id, by=c.by)
    return {"message": "Marked as done."}


def stand_save(c: Ctx) -> dict:
    keys = ("wifi_on", "wifi_name", "wifi_password")                 # the Wi-Fi has its own code on the paper
    before = hbs.get(c.db, c.branch_id)
    after = hbs.save(c.db, c.branch_id, by=c.by, **{k: c.q.get(k) for k in ("wifi_on", "wifi_name", "wifi_password", "instagram", "google_review")})
    return {"message": "Saved. Guests see it the next time they open the page. " + (
        "The Wi-Fi changed: print the stand again." if any(before.get(k) != after.get(k) for k in keys) else "The printed stand stays the same.")}


def customer_pin(c: Ctx) -> dict:
    if not c.q.get("called"):
        raise DashError('First call the number on the account and tick "I called this number".')
    pin = cus.staff_reset_pin(c.db, c.q.get("phone"), by=c.by)
    return {"message": "New PIN made. Read it to the customer now: it is shown only once.", "pin": pin}


def customer_delete(c: Ctx) -> dict:
    if not c.q.get("sure"):
        raise DashError('Tick "Yes, delete this account" first.')
    cus.staff_delete(c.db, c.q.get("phone"), by=c.by)
    return {"message": "The account is deleted. Its orders stay in the records."}


def leads_export(c: Ctx) -> dict:
    rows = _lead_rows(c)
    used = ", ".join(f"{k}={v}" for k, v in c.q.items() if v) or "everybody"
    mkt.log_export(c.db, rows, by=c.by, filters=used[:200], now=c.now)
    return {"csv": mkt.export_csv(c.db, rows), "message": "The download is written to the activity log."}


# ---------------------------------------------------------------- reports
def pairings_count(c: Ctx) -> dict:
    doc = prs.count(c.db, c.branch_id)
    return {"message": f"Counted again: {doc['orders']} orders of the last {doc['days']} days."}


def make_csv(c: Ctx) -> dict:
    """The rows on the screen as a file that opens in Excel (formulas in the text are made harmless by reports.to_csv)."""
    return {"csv": rpt.to_csv([r for r in (c.q.get("rows") or [])[:5000] if isinstance(r, dict)])}


# ---------------------------------------------------------------- store settings
def menu_soon(c: Ctx) -> dict:
    on = mnu.set_show_coming_soon(c.db, bool(c.q.get("on")), by=c.by)
    return {"message": f"Coming soon dishes are now {'shown to' if on else 'hidden from'} customers."}


def _which_branches(c: Ctx) -> list:
    """This branch, or every branch when the box is ticked (only for somebody who works at all branches)."""
    if not c.q.get("everywhere"):
        return [c.branch_id]
    if c.me.get("branch_ids"):
        raise DashError("Your account is not set up for all branches.", 403)
    return list(c.my_branches())


def dish_price(c: Ctx) -> dict:
    where = _which_branches(c)
    d = mad.set_price(c.db, c.q.get("id"), where, c.q.get("price"), by=c.by)
    mad.refresh_search(c.db)
    price = next(b["price_pkr"] for b in d["branches"] if b["branch_id"] == c.branch_id)
    return {"message": f"{d['item_name']} now costs PKR {price:,}" + (" at every branch." if len(where) > 1 else " at this branch.")}


def dish_size(c: Ctx) -> dict:
    if c.me.get("branch_ids"):                                       # a size is the same at every branch
        raise DashError("Sizes count for every branch: only somebody who works at all branches may change them.", 403)
    price, on = c.q.get("price"), c.q.get("on")
    d = mad.set_size(c.db, c.q.get("id"), c.q.get("size"), price=price if price not in (None, "") else None,
                     on=bool(on) if on is not None else None, by=c.by)
    mad.refresh_search(c.db)
    return {"message": f"{d['item_name']}: size saved."}


def dish_switch(c: Ctx) -> dict:
    on, where = bool(c.q.get("on")), _which_branches(c)
    d = mad.set_on_sale(c.db, c.q.get("id"), where, on, without_recipe=bool(c.q.get("without_recipe")), by=c.by)
    mad.refresh_search(c.db)
    return {"message": f"{d['item_name']} is {'on sale' if on else 'off'}" + (" at every branch." if len(where) > 1 else " at this branch.")
            + " Customers see it within 30 seconds."}


def _picture(c: Ctx) -> bytes | None:
    text = str(c.q.get("image") or "").partition(",")[2]             # "data:image/jpeg;base64,...."
    if len(text) * 3 // 4 > bnr.MAX_BYTES:
        raise DashError("The photo is too big (4 MB at most).", 413)
    return base64.b64decode(text) if text else None


def _dish_form(c: Ctx) -> dict:
    return {k: c.q.get(k) for k in ("name", "category_id", "description", "minutes")} | {
        "recipe": [r for r in c.q.get("recipe") or [] if isinstance(r, dict)][:40]}


def dish_add(c: Ctx) -> dict:
    where, photo = _which_branches(c), _picture(c)
    d = mad.add_dish(c.db, **_dish_form(c), price=c.q.get("price"), branch_ids=where, by=c.by)
    done = f"{d['item_name']} is saved, but hidden. Look at it, then press Put on sale."
    if photo:
        try:
            mad.set_photo(c.db, d["_id"], photo, by=c.by)
        except mad.MenuAdminError as exc:                            # the dish is saved: do not lose what was typed
            done += f" The photo was not saved: {exc}"
    return {"message": done, "id": d["_id"]}


def _only_mine(c: Ctx) -> None:
    """A dish that other branches sell too is changed only by somebody who works at all of them."""
    d = c.db["menu_items"].find_one({"_id": str(c.q.get("id") or "")}, {"branches.branch_id": 1}) or {}
    if not {b["branch_id"] for b in d.get("branches") or []} <= set(c.my_branches()):
        raise DashError("Another branch sells this dish too: only somebody who works at all branches may change it.", 403)


def dish_edit(c: Ctx) -> dict:
    _only_mine(c)
    photo = _picture(c)
    d = mad.edit_dish(c.db, c.q.get("id"), **_dish_form(c), by=c.by)
    if photo:
        mad.set_photo(c.db, d["_id"], photo, by=c.by)
    mad.refresh_search(c.db)
    return {"message": f"{d['item_name']} saved."}


def dish_photo(c: Ctx) -> dict:
    _only_mine(c)
    photo = _picture(c)
    if not photo:
        raise DashError("Choose a photo first.")
    mad.set_photo(c.db, c.q.get("id"), photo, by=c.by)
    return {"message": "Photo saved. Customers see it now."}


def dish_delete(c: Ctx) -> dict:
    _only_mine(c)
    d = mad.delete_dish(c.db, c.q.get("id"), by=c.by)
    mad.refresh_search(c.db)
    return {"message": f"{d['item_name']} deleted."}


def dish_marks(c: Ctx) -> dict:
    if c.me.get("branch_ids"):                                       # the labels are the same at every branch
        raise DashError("Labels count for every branch: only somebody who works at all branches may change them.", 403)
    d = mad.set_marks(c.db, c.q.get("id"), special=c.q.get("special"), veg=c.q.get("veg"), by=c.by)
    mad.refresh_search(c.db)
    return {"message": f"{d['item_name']}: labels saved. Customers see them within 30 seconds."}


def _banner(c: Ctx) -> dict:
    b = bnr.get(c.db, c.q.get("id"))
    if c.me.get("branch_ids") and b["branch_ids"] != [c.branch_id]:
        raise DashError("This banner is shown at every branch: only somebody who works at all branches may change it.", 403)
    return b


def banner_save(c: Ctx) -> dict:
    q, old = c.q, _banner(c) if c.q.get("id") else None
    everywhere = bool(q.get("everywhere"))
    if everywhere and c.me.get("branch_ids"):
        raise DashError("Your account is not set up for all branches.", 403)
    text = str(q.get("image") or "").partition(",")[2]               # "data:image/jpeg;base64,...."
    if len(text) * 3 // 4 > bnr.MAX_BYTES:
        raise DashError("The photo is too big (4 MB at most).", 413)
    b = bnr.save(c.db, banner_id=old["_id"] if old else None, title=q.get("title"), text=q.get("text"), link=q.get("link"),
                 dish_id=q.get("dish_id"), branch_ids=[] if everywhere else [c.branch_id], on=bool(q.get("on", True)),
                 until=q.get("until") or None, photo=base64.b64decode(text) if text else None, by=c.by)
    return {"message": f"{b['title']} saved. Customers see it when they open the app again."}


def banner_delete(c: Ctx) -> dict:
    bnr.delete(c.db, _banner(c)["_id"], by=c.by)
    return {"message": "Banner deleted."}


def banner_deals(c: Ctx) -> dict:
    if c.me.get("branch_ids"):
        raise DashError("This counts for every branch: only somebody who works at all branches may change it.", 403)
    on = mnu.set_show_deal_banners(c.db, bool(c.q.get("on")), by=c.by)
    return {"message": f"Deals are now {'shown' if on else 'not shown'} in the banners."}


def branch_address(c: Ctx) -> dict:
    mad.set_address(c.db, _branch(c), c.q.get("address"), by=c.by)
    mad.refresh_search(c.db)
    return {"message": "Address saved. Customers see it within 30 seconds."}


def _branch(c: Ctx) -> str:
    branch = c.q.get("branch_id") or c.branch_id
    if branch not in c.my_branches():
        raise DashError("Your account is not set up for that branch.", 403)
    return branch


def table_add(c: Ctx) -> dict:
    t = rsv.add_table(c.db, _branch(c), seats=c.q.get("seats") or 4, area=c.q.get("area"), by=c.by)
    return {"message": f"{t['label']} added with {t['seats']} seats."}


def table_save(c: Ctx) -> dict:
    t = c.db["tables"].find_one({"_id": str(c.q.get("table_id") or "")})
    if t is None or t["branch_id"] not in c.my_branches():
        raise DashError("This table was not found.", 404)
    t = rsv.update_table(c.db, t["_id"], seats=c.q.get("seats"), label=c.q.get("label"), area=c.q.get("area"),
                         active=c.q.get("active"), by=c.by)
    return {"message": f"{t['label']} saved."}


def ask_vote(c: Ctx) -> dict:
    ast.vote(c.db, c.me, c.q.get("id"), bool(c.q.get("helpful")))
    return {"message": "Thank you, noted." if c.q.get("helpful") else "Thank you. It is in the activity log, so it can be improved."}


def deal_save(c: Ctx) -> dict:
    q = c.q
    d = dls.save_deal(c.db, Catalog(c.db), deal_id=q.get("id") or None, name=q.get("name"), price_pkr=q.get("price"),
                      description=q.get("description") or "", items=[i for i in q.get("items") or [] if i.get("menu_id")],
                      choice_groups_in=[g for g in q.get("groups") or [] if g.get("options")], branches=q.get("branches") or "Both",
                      days=q.get("days") or [], start_time=q.get("start") or None, end_time=q.get("end") or None,
                      valid_until=q.get("valid_until") or None, status=q.get("status") or dls.DRAFT, by=c.by)
    return {"message": f"{d['deal_name']} saved ({d['approval_status']}).", "id": d["_id"]}


def deal_status(c: Ctx) -> dict:
    d = dls.set_status(c.db, Catalog(c.db), c.q.get("id"), c.q.get("status"), by=c.by)
    return {"message": f"{d['deal_name']} is now {str(c.q.get('status')).lower()}."}


def deal_delete(c: Ctx) -> dict:
    dls.delete_deal(c.db, Catalog(c.db), c.q.get("id"), by=c.by)
    return {"message": "Deal deleted."}


def _zone(c: Ctx) -> str:
    zone = str(c.q.get("id") or "")
    if not any(z["zone_id"] == zone for z in dlv.list_zones(c.db, c.branch_id)):
        raise DashError("This branch has no such delivery area.", 404)
    return zone


def zone_save(c: Ctx) -> dict:
    q = c.q
    z = dlv.save_zone(c.db, branch=c.branch_id, zone_id=_zone(c) if q.get("id") else None, area=q.get("area"),
                      aliases=q.get("aliases"), fee_pkr=q.get("fee"), min_order_pkr=q.get("min") or 0, free_above_pkr=q.get("free"),
                      eta_minutes=q.get("eta"), active=bool(q.get("active", True)), by=c.by)
    return {"message": f"{z['area']} saved: fee PKR {z['fee_pkr']:,}, about {z['eta_minutes']} min."}


def zone_switch(c: Ctx) -> dict:
    z = dlv.set_active(c.db, _zone(c), bool(c.q.get("active")), by=c.by)
    return {"message": f"Delivery to {z['area']} is {'on again' if c.q.get('active') else 'paused'}."}


def zone_delete(c: Ctx) -> dict:
    dlv.delete_zone(c.db, _zone(c), by=c.by)
    return {"message": "Area removed."}


def zone_export(c: Ctx) -> dict:
    return {"csv": dlv.export_csv(c.db, c.branch_id)}


def zone_import(c: Ctx) -> dict:
    if c.me.get("branch_ids"):
        raise DashError("The file can change every branch: only somebody who works at all branches may import it.", 403)
    r = dlv.import_csv(c.db, str(c.q.get("text") or ""), by=c.by)
    return {"message": f"{r['saved']} areas saved from the file.", "problems": r["problems"][:10]}


def hours_close(c: Ctx) -> dict:
    minutes = c.q.get("minutes")
    if not minutes:                                                     # "rest of today" = until 6 in the morning
        six = c.now.replace(hour=6, minute=0, second=0, microsecond=0)
        six = six if six > c.now else six + timedelta(days=1)
        minutes = max(15, int((six - c.now).total_seconds() // 60))
    h = hrs.close_now(c.db, c.branch_id, minutes=int(minutes), reason=c.q.get("reason"), by=c.by)
    return {"message": f"Customer orders are paused until {h['closed_now']['until'][11:16]}. Staff orders still work."}


def hours_open(c: Ctx) -> dict:
    hrs.reopen(c.db, c.branch_id, by=c.by)
    return {"message": "Open again: customers can order."}


def hours_week(c: Ctx) -> dict:
    hrs.set_week(c.db, c.branch_id, always_open=bool(c.q.get("always_open")), week=c.q.get("week"), by=c.by)
    return {"message": "Opening hours saved."}


def hours_add_date(c: Ctx) -> dict:
    hrs.add_closed_date(c.db, c.branch_id, c.q.get("date"), c.q.get("reason"), by=c.by)
    return {"message": f"Closed on {c.q.get('date')}."}


def hours_remove_date(c: Ctx) -> dict:
    hrs.remove_closed_date(c.db, c.branch_id, c.q.get("date"), by=c.by)
    return {"message": f"{c.q.get('date')} is a normal day again."}


def raast_save(c: Ctx) -> dict:
    s = rst.save(c.db, c.branch_id, on=bool(c.q.get("on")), iban=c.q.get("iban"), title=c.q.get("title"), by=c.by)
    return {"message": f"Payment QR is on for {s['title']}." if s["on"] else "Payment QR is off."}


def printing_save(c: Ctx) -> dict:
    fields = ("paper_mm", "kitchen_copies", "bill_copies", "auto_print_kitchen", "direct_to_kitchen", "auto_print_bill", "menu_qr", "name", "address",
              "phone", "ntn", "footer", "stations")
    pst.save(c.db, c.branch_id, {k: c.q[k] for k in fields if k in c.q}, by=c.by,
             known_categories={x.get("category_name") for x in Catalog(c.db).categories()})
    return {"message": "Printing settings saved for this branch."}


def printing_logo(c: Ctx) -> dict:
    if c.q.get("remove"):
        pst.save(c.db, c.branch_id, {"logo": None}, by=c.by)
        return {"message": "Logo removed."}
    text = str(c.q.get("image") or "").partition(",")[2]                # "data:image/png;base64,...."
    if len(text) * 3 // 4 > LOGO_MAX_BYTES:
        raise DashError("The picture is too big (2 MB at most).", 413)
    pst.save(c.db, c.branch_id, {"logo": pst.prepare_logo(base64.b64decode(text))}, by=c.by)
    return {"message": "Logo saved. It prints in black and white at the top of the bill."}


def printing_test(c: Ctx) -> dict:
    s, at = pst.get(c.db, c.branch_id), c.now.isoformat()
    if c.q.get("kind") == "bill":
        texts = tkt.bill_tickets({
            "bill_no": "BILL-TEST", "branch_name": "Test branch", "created_at": at, "customer": "Test Print",
            "lines": [{"qty": 2, "item_name": "Chicken Biryani", "line_total_pkr": 840}], "subtotal": 840, "tax": 0, "total": 840,
            "paid": 840, "tips": 0, "balance": 0, "status": bil.PAID, "payments": [{"method": "cash", "amount": 840}],
            "tax_percent": None}, s)
    else:
        texts = tkt.kitchen_tickets(c.db, {
            "order_no": "ORD-TEST-0001", "order_type": "pickup", "created_at": at, "customer": {"name": "Test Print"},
            "note": "This is a test ticket", "lines": [{"qty": 2, "item_name": "Chicken Biryani", "menu_id": "MENU001"},
                                                      {"qty": 1, "item_name": "Mint Margarita", "menu_id": "MENU029"}]}, s)
    return {"print": _print(texts, "Test print", s["paper_mm"])}


# ---------------------------------------------------------------- staff accounts
def staff_add(c: Ctx) -> dict:
    u = stf.create_user(c.db, username=c.q.get("username"), name=c.q.get("name"), role=c.q.get("role"), pin=c.q.get("pin"),
                        branch_ids=c.q.get("branch_ids") or [], by=c.by)
    return {"message": f"Added {u['name']} ({u['username']}) as {u['role']}. Give them their username and PIN."}


def staff_save(c: Ctx) -> dict:
    stf.update_user(c.db, c.q.get("username"), role=c.q.get("role"), branch_ids=c.q.get("branch_ids") or [],
                    active=bool(c.q.get("active")), by=c.by)
    return {"message": f"Saved {c.q.get('username')}."}


def staff_pin(c: Ctx) -> dict:
    stf.set_pin(c.db, c.q.get("username"), c.q.get("pin"), by=c.by)
    return {"message": f"New PIN set for {c.q.get('username')}; the account is unlocked."}


def role_save(c: Ctx) -> dict:
    stf.set_role_permissions(c.db, c.q.get("role"), c.q.get("permissions") or [], by=c.by)
    return {"message": f"Saved what a {c.q.get('role')} may do. It applies from their next click."}


# name in the address: (function, the permissions of which ANY ONE is enough)
# () = the function checks the permission itself, because it depends on the order or booking.
ACTIONS = {
    "order.status": (order_status, ()), "order.new": (order_new, ("orders.create",)),
    "raast.save": (raast_save, ("raast.manage",)),
    "order.transfer": (order_transfer, ("payments.take",)),
    "order.rider": (order_rider, ("orders.handover",)), "order.print": (order_print, ("kitchen.update",)),
    "order.autoprint": (auto_print, ("kitchen.update",)),
    "rider.hand_in": (rider_hand_in, ("payments.take",)), "rider.card": (rider_card, ("payments.take",)),
    "rider.add": (rider_add, ("riders.manage",)), "rider.save": (rider_save, ("riders.manage",)),
    "table.walk_in": (walk_in, ("floor.manage",)), "table.new_pin": (table_new_pin, ("floor.manage",)),
    "table.done": (table_done, ("floor.manage",)), "booking.create": (booking_create, ("reservations.manage",)),
    "booking.status": (booking_status, ()), "booking.allow": (booking_allow, ("reservations.manage",)),
    "bill.create": (bill_create, ("bills.manage",)), "bill.discount": (bill_discount, ("bills.manage",)),
    "bill.pay": (bill_pay, ("payments.take",)), "bill.void": (bill_void, ("bills.manage",)),
    "bill.credit": (bill_credit, ("bills.manage",)), "bill.points": (bill_points, ("bills.manage",)),
    "bill.print": (bill_print, ("bills.manage",)), "bill.charge": (bill_charge, ("bills.manage",)),
    "bill.code": (bill_code, ("bills.manage",)), "promo.save": (promo_save, ("store.manage",)),
    "expense.add": (expense_add, ("expenses.manage",)), "expense.cancel": (expense_cancel, ("expenses.manage",)),
    "salary.set": (salary_set, ("payroll.manage",)), "salary.entry": (salary_entry, ("payroll.manage",)),
    "salary.pay": (salary_pay, ("payroll.manage",)), "salary.cancel": (salary_cancel, ("payroll.manage",)),
    "supplier.add": (supplier_add, ("suppliers.pay",)), "supplier.cancel": (supplier_cancel, ("suppliers.pay",)),
    "supplier.days": (supplier_days, ("suppliers.pay",)), "supplier.assign": (supplier_assign, ("suppliers.pay",)),
    "schedule.save": (schedule_save, ("schedule.manage",)), "schedule.shifts": (schedule_shifts, ("schedule.manage",)),
    "schedule.copy": (schedule_copy, ("schedule.manage",)),
    "gift.sell": (gift_sell, ("giftcards.sell",)), "gift.check": (gift_check, ("giftcards.sell", "payments.take")),
    "gift.code": (gift_code, ("giftcards.sell",)), "gift.cancel": (gift_cancel, ("giftcards.sell",)), "bill.gift": (bill_gift, ("payments.take",)),
    "tax.save": (tax_save, ("tax.manage",)), "tax.test": (tax_test, ("tax.manage",)),
    "bill.whatsapp": (bill_whatsapp, ("bills.manage",)), "rooms.save": (rooms_save, ("charges.manage",)),
    "dish.add": (dish_add, ("store.manage",)), "dish.edit": (dish_edit, ("store.manage",)), "dish.photo": (dish_photo, ("store.manage",)), "dish.delete": (dish_delete, ("store.manage",)),
    "charges.save": (charges_save, ("charges.manage",)),
    "attendance.in": (attendance_in, ()), "attendance.out": (attendance_out, ()),      # everybody, only for themselves
    "attendance.correct": (attendance_correct, ("attendance.manage",)),
    "dish.marks": (dish_marks, ("store.manage",)), "banner.save": (banner_save, ("store.manage",)),
    "banner.delete": (banner_delete, ("store.manage",)), "banner.deals": (banner_deals, ("store.manage",)),
    "day.start": (day_start, ("day.start", "day.manage")), "day.move": (day_move, ("day.manage",)),
    "day.close": (day_close, ("day.manage",)),
    "stock.waste": (stock_waste, ("inventory.waste",)), "stock.adjust": (stock_adjust, ("inventory.waste",)),
    "po.auto": (po_auto, ("purchasing.manage",)), "po.save": (po_save, ("purchasing.manage",)),
    "po.step": (po_step, ("purchasing.manage",)), "po.receive": (po_receive, ("inventory.receive",)),
    "delivery.book": (delivery_book, ("inventory.receive",)),
    "count.start": (count_start, ("inventory.count",)), "count.save": (count_save, ("inventory.count",)),
    "count.finish": (count_finish, ("inventory.count",)), "count.cancel": (count_cancel, ("inventory.approve",)),
    "chat.reply": (chat_reply, ("chats.reply",)), "chat.back": (chat_back, ("chats.reply",)),
    "complaint.note": (complaint_note, ("complaints.manage",)), "complaint.resolve": (complaint_resolve, ("complaints.manage",)),
    "ratings.public": (ratings_public, ("store.manage",)), "loyalty.on": (loyalty_on, ("store.manage",)),
    "loyalty.extra": (loyalty_extra, ("store.manage",)), "stand.save": (stand_save, ("store.manage",)),
    "suggestion.done": (suggestion_done, ("complaints.manage",)),
    "customer.pin": (customer_pin, ("customers.manage",)), "customer.delete": (customer_delete, ("customers.delete",)),
    "leads.export": (leads_export, ("leads.export",)), "pairings.count": (pairings_count, ("reports.view",)),
    "csv": (make_csv, ("reports.view",)),
    "menu.soon": (menu_soon, ("store.manage",)), "dish.price": (dish_price, ("store.manage",)),
    "dish.size": (dish_size, ("store.manage",)), "dish.switch": (dish_switch, ("store.manage",)),
    "branch.address": (branch_address, ("branches.manage",)), "table.add": (table_add, ("branches.manage",)),
    "table.save": (table_save, ("branches.manage", "tables.edit")), "ask.vote": (ask_vote, ("assistant.use",)),
    "deal.save": (deal_save, ("store.manage",)),
    "deal.status": (deal_status, ("store.manage",)), "deal.delete": (deal_delete, ("store.manage",)),
    "zone.save": (zone_save, ("store.manage",)), "zone.switch": (zone_switch, ("store.manage",)),
    "zone.delete": (zone_delete, ("store.manage",)), "zone.export": (zone_export, ("store.manage",)),
    "zone.import": (zone_import, ("store.manage",)),
    "hours.close": (hours_close, ("store.manage",)), "hours.open": (hours_open, ("store.manage",)),
    "hours.week": (hours_week, ("store.manage",)), "hours.add_date": (hours_add_date, ("store.manage",)),
    "hours.remove_date": (hours_remove_date, ("store.manage",)),
    "printing.save": (printing_save, ("printing.manage",)), "printing.logo": (printing_logo, ("printing.manage",)),
    "printing.test": (printing_test, ("printing.manage",)),
    "staff.add": (staff_add, ("staff.manage",)), "staff.save": (staff_save, ("staff.manage",)),
    "staff.pin": (staff_pin, ("staff.manage",)), "role.save": (role_save, ("staff.manage",)),
}
