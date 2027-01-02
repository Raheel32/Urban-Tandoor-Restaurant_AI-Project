"""
What each screen of the staff dashboard shows. One function per screen: (Ctx) -> a dict the React app draws.
SCREENS at the bottom connects the name in the address to the function and the permission it needs.
"""
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from urllib.parse import quote

from chatbot import cards
from chatbot.catalog import Catalog
from chatbot.imagestore import OUR_PHOTOS, ImageStore
from chatbot.clock import now_pkt

from .. import table_access as tac
from .. import activity, assistant as ast, attendance as att, banners as bnr, bills as bil, charges as chg, complaints as cmp, config, customers as cus, days as dys, deals as dls
from .. import delivery as dlv, hours as hrs, inventory as inv, livechat as lch, loyalty as loy, marketing as mkt
from .. import menu_admin as mad, menu_settings as mnu, orders as svc, pairings as prs, print_settings as pst, raast as rst, ratings as rtg, rooms as rms
from .. import giftcards as gft, ownerreport as own, schedule as sch, suppliers as sup
from .. import expenses as exp, payroll as prl, profit as prf, promos as prm, taxinvoice as txi
from .. import hub as hbs, rewards as rwd, suggestions as sgs
from .. import reports as rpt, reservations as rsv, riders as rdr, staff as stf, tickets as tkt
from ..money import money, out
from . import DashError

ACTIVITY_GROUPS = {"orders": ("order.",), "bookings": ("reservation.", "table."), "bills": ("bill.",), "days": ("day.",),
                   "stock": ("inventory.", "po."), "staff": ("staff.",), "ai": ("assistant.",), "accounts": ("customer.",),
                   "chats": ("chat.",), "complaints": ("complaint.",), "ratings": ("rating.",), "loyalty": ("loyalty.",),
                   "riders": ("rider.",), "leads": ("leads.",), "payment QR": ("raast.",), "menu": ("menu.", "branch.", "banner."), "charges": ("charge.", "bill.charge", "room."),
                   "attendance": ("attendance.",), "expenses": ("expense.",), "salaries": ("salary.",),
                   "promo codes": ("promo.",), "tax": ("tax.",), "suppliers": ("supplier.",), "schedule": ("schedule.",), "gift cards": ("gift.",), "suggestions": ("suggestion.",), "QR stand": ("hub.",)}


@dataclass
class Ctx:
    """Everything a screen or a button needs: the database, who is asking, at which branch, and what they sent."""
    db: object
    me: dict
    branch_id: str
    q: dict = field(default_factory=dict)
    now: datetime = field(default_factory=now_pkt)

    @property
    def by(self) -> str:
        return self.me.get("name") or "staff"

    def may(self, *permissions: str) -> bool:
        return any(stf.can(self.db, self.me, p, self.branch_id) for p in permissions)

    def my_branches(self) -> dict:
        return {b["_id"]: b["branch_name"] for b in self.db["branches"].find({}, {"branch_name": 1}).sort("_id")
                if stf.can_use_branch(self.me, b["_id"])}


# ---------------------------------------------------------------- orders
def order_out(c: Ctx, o: dict) -> dict:
    """One order for a card. Chosen fields only: nothing internal (chat ids, network addresses) leaves the server."""
    accepted = next((h["at"] for h in reversed(o.get("status_history", [])) if h["status"] == svc.CONFIRMED), None)
    sent = next((h["at"] for h in reversed(o.get("status_history", [])) if h["status"] == svc.OUT_FOR_DELIVERY), None)
    drop, pay, call = o.get("delivery") or {}, o.get("payment") or {}, o.get("call_to_confirm") or {}
    lines = [{"qty": ln["qty"], "name": ln["item_name"] + svc.size_suffix(ln.get("size")),
              "extras": [a["name"] for a in ln.get("add_ons") or []], "note": ln.get("notes"),
              "parts": [{"qty": p["qty"] * ln["qty"], "name": p["item_name"]} for p in ln.get("parts") or []]}
             for ln in o["lines"]]
    return {"no": o["order_no"], "status": o["status"], "status_text": svc.status_label(o), "type": o["order_type"],
            "source": o.get("source"), "created_at": o.get("created_at"),
            "age": svc.minutes_since(o.get("created_at"), c.now), "cooking": svc.minutes_since(accepted, c.now),
            "on_road": svc.minutes_since(sent, c.now), "estimate": o.get("estimated_minutes"),
            "customer": o["customer"]["name"], "phone": o["customer"].get("phone"), "table_no": o.get("table_no"),
            "address": drop.get("address"), "landmark": drop.get("landmark"), "instructions": drop.get("instructions"),
            "area": drop.get("area"), "ride_minutes": o.get("delivery_minutes"), "pickup_at": o.get("pickup_at"),
            "lines": lines, "note": o.get("note"), "subtotal": o["subtotal_pkr"], "total": o["total_pkr"],
            "fee": o.get("delivery_fee_pkr"), "points": (o.get("points") or {}).get("used"),
            "payment": pay.get("method", ""), "needs_transfer": bool(svc.needs_transfer(o)),
            "transfer_by": (pay.get("transfer") or {}).get("received_by"),
            "call_reasons": call.get("reasons") if o["status"] == svc.PENDING and svc.needs_call(o) else None,
            "called_by": call.get("confirmed_by"), "rider": o.get("rider"), "printed": bool(o.get("kitchen_printed_at")),
            "walk_in": bool(o.get("walk_in")), "partner": o.get("partner"), "bill_no": o.get("bill_no"), "paid": pay.get("status") == "paid",
            "can_cancel": may_cancel(c, o)}


def may_cancel(c: Ctx, o: dict) -> bool:
    """Who may cancel this order now: people with "orders.cancel"; and somebody who makes orders may cancel one that staff
    made, until the kitchen is ready with it (the guest changed their mind at the counter)."""
    return o["status"] in svc.OPEN_STATUSES and (c.may("orders.cancel") or (
        c.may("orders.create") and o.get("source") == "staff" and o["status"] in (svc.PENDING, svc.CONFIRMED)))


def _orders(c: Ctx, *statuses, **kw) -> list:
    return [order_out(c, o) for o in svc.list_orders(c.db, branch_id=c.branch_id, statuses=list(statuses) or None,
                                                     oldest_first=True, **kw)]


def _riders(c: Ctx) -> list:
    return [{"phone": r["phone"], "name": r["name"]} for r in rdr.list_riders(c.db, c.branch_id)]


def _to_make(orders: list) -> list:
    n = Counter()
    for o in orders:
        for ln in o["lines"]:
            n[ln["name"]] += ln["qty"]
    return [{"name": k, "qty": v} for k, v in n.most_common()]


def new_orders(c: Ctx) -> dict:
    return {"day_ready": dys.ready_for_orders(c.db, c.branch_id), "orders": _orders(c, svc.PENDING)}


def kitchen(c: Ctx) -> dict:
    s = pst.get(c.db, c.branch_id)
    cooking = _orders(c, svc.CONFIRMED)
    return {"cooking": cooking, "ready": _orders(c, svc.READY), "to_make": _to_make(cooking),
            "stations": pst.station_names(s), "auto_print": s["auto_print_kitchen"], "paper_mm": s["paper_mm"]}


def handover(c: Ctx) -> dict:
    return {"ready": _orders(c, svc.READY), "out": _orders(c, svc.OUT_FOR_DELIVERY), "riders": _riders(c)}


def board(c: Ctx) -> dict:
    """The order board: new, cooking, ready and out for delivery side by side. Each column only for who works with it."""
    r = {"day_ready": dys.ready_for_orders(c.db, c.branch_id), "riders": []}
    if c.may("orders.accept"):
        r["new"] = _orders(c, svc.PENDING)
    if c.may("kitchen.update"):
        r |= kitchen(c)
    elif c.may("orders.create"):                                  # to look at, and to cancel an order they made
        r |= {"cooking": _orders(c, svc.CONFIRMED), "to_make": []}
    if c.may("orders.handover"):
        r |= handover(c)
    return r


def order_form(c: Ctx) -> dict:
    """Everything the New order screen needs: this branch's dishes, deals, delivery areas and tables."""
    cat = Catalog(c.db)
    known, add_ons = {}, {}
    for i in cat.items():
        v = mad.view(i, c.branch_id)
        known[i["menu_id"]] = [{k: s[k] for k in ("id", "name", "price")} for s in (v or {}).get("sizes", []) if s["on"]]
        add_ons[i["menu_id"]] = [{"id": a["addon_id"], "name": a.get("addon_name") or a["addon_id"], "price": a.get("price_pkr") or 0}
                                 for a in i.get("addons") or [] if a.get("selectable") == "Yes"]
    seated = {t["table_no"]: t["state"] for t in rsv.floor(c.db, c.branch_id)}
    return {"day_ready": dys.ready_for_orders(c.db, c.branch_id), "types": [t for t in config.ORDER_TYPES],
            "payments": list(config.PAYMENT_CHOICES),
            "categories": [{"name": s["category"], "dishes": [
                {"id": d["menu_id"], "name": d["name"], "price": d["price_pkr"], "can": d["can_add"], "low": d["status"] == "LOW",
                 "sizes": known.get(d["menu_id"], []), "extras": add_ons.get(d["menu_id"], [])}
                for d in s["items"] if d["status"] not in ("NOT_HERE", "DISABLED")]}
                for s in cards.menu_sections(cat, c.db, c.branch_id)],
            "deals": [{"id": d["deal_id"], "name": d["name"], "price": d["price_pkr"], "includes": d["includes"], "choices": d["choices"]}
                      for d in dls.list_for_branch(c.db, cat, cat.branch(c.branch_id), c.now) if d["can_order"]],
            "areas": [{"name": z["area"], "fee": z["fee_pkr"], "min": z.get("min_order_pkr"), "free_above": z.get("free_above_pkr")}
                      for z in dlv.list_zones(c.db, c.branch_id, active_only=True)],
            "delivery_fee": config.DELIVERY_FEE_PKR,
            "tables": [{"no": t["table_no"], "label": t["label"], "seated": seated.get(t["table_no"]) == "occupied",
                        "room": rms.text(room) if (room := rms.for_table(c.db, c.branch_id, t["table_no"])) else None}
                       for t in rsv.list_tables(c.db, c.branch_id, active_only=True)]}


def order_customer(c: Ctx) -> dict:
    """A guest calls: who is this number? The name and address of their last orders, so nobody has to spell them again."""
    phone = svc.normalize_phone(c.q.get("phone"))
    if not phone:
        return {"found": False, "phone": None}
    past = list(c.db["orders"].find({"customer.phone": phone}, {"customer": 1, "delivery": 1, "status": 1})
                .sort([("created_at", -1)]).limit(20))
    if not past:
        return {"found": False, "phone": phone}
    home = next((o["delivery"] for o in past if o.get("delivery")), {})
    return {"found": True, "phone": phone, "name": past[0]["customer"]["name"], "orders": len(past),
            "address": home.get("address"), "area": home.get("area"), "landmark": home.get("landmark"),
            "instructions": home.get("instructions")}


def raast_code(c: Ctx) -> dict:
    """The payment QR for an amount (a part of a bill, or a bill with a tip) on the cashier's screen."""
    s = rst.get(c.db, c.branch_id)
    return {"on": s["on"], "code": rst.qr(c.db, c.branch_id, c.q.get("amount") or 0, lambda: c.now)}


def payments(c: Ctx) -> dict:
    """Store settings > Payment QR. The full account number never leaves the server."""
    s = rst.get(c.db, c.branch_id)
    return {"on": s["on"], "account": rst.mask(s["iban"]), "title": s["title"], "updated_at": s["updated_at"],
            "updated_by": s["updated_by"], "test": rst.qr(c.db, c.branch_id, 10, lambda: c.now)}


def today(c: Ctx) -> dict:
    rows = svc.list_orders(c.db, branch_id=c.branch_id, business_date=c.now.date().isoformat(), limit=500)
    done = [o for o in rows if o["status"] == svc.COMPLETED]
    return {"orders": len(rows), "completed": len(done),
            "sales": sum(o["total_pkr"] for o in done) if c.may("payments.take", "reports.view") else None,
            "stopped": sum(o["status"] in (svc.REJECTED, svc.CANCELLED) for o in rows),
            "rows": [order_out(c, o) for o in rows]}


def search(c: Ctx) -> dict:
    """Orders of any day at this branch: the last digits of the number, part of a name, or part of a phone number."""
    text = " ".join(str(c.q.get("q") or "").split())[:40]
    number = re.fullmatch(r"(?:#|ORD-?)?(?:20\d\d-)?0*(\d{1,6})", text, re.I)
    digits = re.sub(r"\D", "", text)
    bill_number = re.fullmatch(r"BILL-?(?:20\d\d-)?0*\d{1,6}", text, re.I)
    if bill_number:                                                 # clearly a bill: do not look for orders with this number
        return {"rows": [], "short": False, "bills": _find_bills(c, text, []) if c.may("bills.manage") else []}
    if len(text) < 2 and not number:
        return {"rows": [], "bills": [], "short": True}
    ors = [{"_id": {"$regex": f"-0*{number[1]}$"}}] if number else []
    if re.search(r"[^\W\d_]", text) and not number:
        ors.append({"customer.name": {"$regex": re.escape(text), "$options": "i"}})
    if len(digits) >= 4 and re.fullmatch(r"[\d\s+-]+", text):
        ors.append({"customer.phone": {"$regex": digits.lstrip("0")[-10:] or digits}})
    found = c.db["orders"].find({"branch_id": c.branch_id, "$or": ors}, {"_id": 1}).sort("_id", -1).limit(30) if ors else []
    numbers = [o["_id"] for o in found]
    rows = svc.list_orders(c.db, branch_id=c.branch_id, order_nos=numbers, limit=30) if numbers else []
    return {"rows": [{**order_out(c, o), "date": o.get("business_date")} for o in rows], "short": False,
            "bills": _find_bills(c, text, numbers) if c.may("bills.manage") else []}


def _find_bills(c: Ctx, text: str, order_nos: list) -> list:
    """Bills of any day: the last digits of the bill number, part of the name on it, or an order found above."""
    number = re.fullmatch(r"(?:#|BILL-?)?(?:20\d\d-)?0*(\d{1,6})", text, re.I)
    ors = [{"_id": {"$regex": f"-0*{number[1]}$"}}] if number else []
    if re.search(r"[^\W\d_]", text) and not number:
        ors.append({"customer": {"$regex": re.escape(text), "$options": "i"}})
    if order_nos and not number:
        ors.append({"order_nos": {"$in": order_nos}})
    found = c.db["bills"].find({"branch_id": c.branch_id, "$or": ors}, {"_id": 1}).sort("_id", -1).limit(20) if ors else []
    rows = [bil.get_bill(c.db, b["_id"]) for b in found]
    return [{**{k: b.get(k) for k in ("bill_no", "customer", "total", "balance", "status", "table_nos")}, "date": b.get("business_date")}
            for b in rows]


def riders(c: Ctx) -> dict:
    road = Counter((o.get("rider") or {}).get("name") or "No rider chosen" for o in
                   svc.list_orders(c.db, branch_id=c.branch_id, statuses=[svc.OUT_FOR_DELIVERY]))
    names = c.my_branches()
    can_bill, can_edit = c.may("payments.take"), c.may("riders.manage")
    held = rdr.outstanding(c.db, c.branch_id)
    return {"on_road": [{"name": k, "orders": v} for k, v in road.items()], "day_open": bool(dys.current_day(c.db, c.branch_id)),
            "cash_total": sum(r["cash"] for r in held), "cards_total": sum(len(r["cards"]) for r in held),
            "held": [{**r, "phone_text": rdr.local_phone(r["phone"])} for r in held] if can_bill else [],
            "past": rdr.hand_ins(c.db, c.branch_id) if can_bill else [],
            "riders": [{k: r.get(k) for k in ("phone", "phone_text", "name", "branch_ids", "active")}
                       for r in rdr.list_riders(c.db, active_only=False) if set(r["branch_ids"]) & set(names)] if can_edit else [],
            "link": f"{config.CUSTOMER_APP_URL}/#/rider" if config.CUSTOMER_APP_URL else None}


# ---------------------------------------------------------------- floor and bookings
def booking_out(c: Ctx, r: dict | None) -> dict | None:
    if not r:
        return None
    return {"no": r["reservation_no"], "date": r["date"], "time": r["time"], "party": r["party_size"], "tables": r["table_nos"],
            "guest": r["guest"]["name"], "phone": r["guest"].get("phone"), "status": r["status"],
            "status_text": rsv.STATUS_TEXT[r["status"]], "note": r.get("note"),
            "seated_minutes": svc.minutes_since(r.get("seated_at"), c.now)}


def floor(c: Ctx) -> dict:
    tables, access, asked = rsv.floor(c.db, c.branch_id), tac.all_for(c.db, c.branch_id), tac.open_requests(c.db, c.branch_id)
    return {"tables": [{"no": t["table_no"], "label": t["label"], "seats": t["seats"], "area": t.get("area"), "state": t["state"],
                        "seated": booking_out(c, t["seated"]), "next": booking_out(c, t["next_booking"]),
                        "orders": t["open_orders"], "unpaid": t["unpaid"], "pin": (access.get(t["table_no"]) or {}).get("pin"),
                        "asked": [{"id": r["_id"], "kind": r["kind"], "minutes": svc.minutes_since(r["at"], c.now)}
                                  for r in asked if r["table_no"] == t["table_no"]]} for t in tables]}


def table_qr(c: Ctx) -> dict:
    """The links for the QR codes on the tables. They never change, so they are printed once."""
    access = tac.all_for(c.db, c.branch_id)
    return {"branch": c.my_branches()[c.branch_id], "app": config.CUSTOMER_APP_URL,
            "tables": [{"no": t["table_no"], "label": t["label"], "area": t.get("area"),
                        "url": f"{config.CUSTOMER_APP_URL}/#/t/{access[t['table_no']]['code']}"}
                       for t in rsv.list_tables(c.db, c.branch_id, active_only=True)]}


def table_choices(c: Ctx) -> dict:
    """The free tables that suit a party, now (a walk-in) or at a date and time (a booking)."""
    return rsv.table_options(c.db, branch=c.branch_id, party_size=int(c.q.get("party") or 2), date=c.q.get("date") or None,
                             time=c.q.get("time") or None)


def reservations(c: Ctx) -> dict:
    rsv.expire_no_shows(c.db, branch_id=c.branch_id)
    day = c.q.get("day") or c.now.date().isoformat()
    return {"day": day, "slot_minutes": config.RES_SLOT_MINUTES,
            "last_day": (c.now.date() + timedelta(days=config.RES_MAX_DAYS_AHEAD)).isoformat(),
            "blocked": rsv.blocked_numbers(c.db, c.branch_id),
            "rows": [booking_out(c, r) for r in rsv.list_reservations(c.db, branch_id=c.branch_id, date=day)]}


# ---------------------------------------------------------------- money
def bills(c: Ctx) -> dict:
    ready, tables, visits = [], {}, {}
    for o in bil.unbilled_orders(c.db, c.branch_id):
        if o.get("reservation_no"):
            tables.setdefault(o["reservation_no"], []).append(o)
        elif o.get("table_visit"):                                    # guests at a table who were not seated on the Floor screen
            visits.setdefault(o["table_visit"], []).append(o)
        else:
            ready.append({"order_no": o["order_no"], "type": o["order_type"], "customer": o["customer"]["name"],
                          "total": o["total_pkr"], "status_text": svc.status_label(o)})
    for key, group in [*visits.items(), *tables.items()]:
        ready.insert(0, {**({"reservation_no": key} if key in tables else {"order_nos": [o["order_no"] for o in group]}), "key": key, "type": "dine_in", "customer": group[0]["customer"]["name"],
                         "tables": sorted({o["table_no"] for o in group if o.get("table_no")}), "orders": len(group),
                         "total": sum(o["subtotal_pkr"] for o in group), "status_text": "Ready to bill"})
    brief = ("bill_no", "customer", "total", "balance", "tips", "status")
    done = [b for b in bil.list_bills(c.db, branch_id=c.branch_id, business_date=c.now.date().isoformat(), limit=200)
            if b["status"] in (bil.PAID, bil.VOID)]
    return {"day_open": bool(dys.current_day(c.db, c.branch_id)), "ready": ready,
            "open": [{k: b.get(k) for k in brief}
                     for b in bil.list_bills(c.db, branch_id=c.branch_id, statuses=list(bil.OPEN_BILL_STATUSES))],
            "done": [{**{k: b.get(k) for k in brief}, "paid_with": sorted({bil.METHODS[p["method"]] for p in b["payments"]})}
                     for b in done]}


def bill(c: Ctx) -> dict:
    b = bil.get_bill(c.db, c.q.get("bill_no"))
    if b["branch_id"] != c.branch_id:
        raise DashError("That bill belongs to the other branch.", 404)
    choices = set()
    for no in b.get("order_nos") or []:
        try:
            choices.add((svc.get_order(c.db, no).get("payment") or {}).get("choice"))
        except svc.OrderError:
            pass
    first = b["status"] == bil.UNPAID and not b.get("payments")
    members = []
    for m in loy.bill_members(c.db, b) if loy.is_on(c.db) or b.get("points") else []:
        members.append({"name": m["name"], "phone": m["phone"], "masked": svc.mask_phone(m["phone"]), "points": m["points"],
                        "usable": loy.usable_on_bill(c.db, b, m["phone"]) if first else 0, "locked": loy.is_locked(c.db, m["phone"])})
    keep = ("bill_no", "customer", "status", "lines", "subtotal", "discount", "points", "points_staff", "tax", "tax_percent",
            "charges", "channel", "delivery_fee", "total", "paid", "balance", "tips", "payments", "order_nos", "delivery_fee_note",
            "created_at")
    return {**{k: b.get(k) for k in keep}, "receipt": bil.receipt_text(b), "can_change": first,
            "ready_charges": chg.get(c.db, c.branch_id)["charges"] if first else [], "auto_print": pst.get(c.db, c.branch_id)["auto_print_bill"],
            "method": choices.pop() if len(choices) == 1 else "cash", "points_on": loy.is_on(c.db) or bool(b.get("points")),
            "members": members, "day_open": bool(dys.current_day(c.db, c.branch_id)),
            "credits": [{"id": x["_id"], "amount": x["amount_pkr"], "complaint_no": x["complaint_no"],
                         "approved_by": x["approved_by"], "until": x["valid_until"]} for x in cmp.credits_for_bill(c.db, b)]
            if first and not b.get("discount") else [],
            "shares": bil.split(c.db, b["bill_no"], int(c.q["parts"])) if int(c.q.get("parts") or 1) > 1 else None}


def day(c: Ctx) -> dict:
    """Day close. The cash sales and the expected amount stay hidden until a count is sent: a blind count."""
    d = dys.current_day(c.db, c.branch_id)
    history = [{"day_no": x["day_no"], "date": x["business_date"], "closed_at": x.get("closed_at"), "by": x.get("closed_by"),
                "notes": x.get("notes"), "net_sales": x["totals"]["net_sales"], "tips": x["totals"]["tips"], "expected": x["expected_cash"],
                "counted": x["counted_cash"], "over_short": x["over_short"], "to_bank": x["to_bank"], "note": x.get("note")}
               for x in dys.list_days(c.db, c.branch_id, limit=10) if x["status"] == dys.CLOSED]
    base = {"day": None, "history": history, "notes": list(dys.NOTES_PKR), "default_float": config.DEFAULT_FLOAT_PKR}
    if not d:
        return base
    t = dys.day_totals(c.db, d)
    shown = {"card": t["sales_by_method"]["card"], "online": t["sales_by_method"]["online"],
             "foodpanda": t["sales_by_method"]["foodpanda"], "gift": t["sales_by_method"].get("gift", 0), "tips": t["tips"],
             "discounts": t["discounts"], "points": t["points"], "voids": t["bills_voided"], "bills_paid": t["bills_paid"],
             "refunds": out(sum((money(x) for x in t["refunds_by_method"].values()), money(0)))}
    count = None
    if c.q.get("counted") not in (None, ""):
        counted = money(c.q["counted"])
        diff = out(counted - money(t["expected_cash"]))
        count = {"counted": out(counted), "expected": t["expected_cash"], "difference": diff, "cash": t["sales_by_method"]["cash"],
                 "parts": {"opening": d["opening_float"], "sales": t["sales_by_method"]["cash"], "tips": t["tips_by_method"]["cash"],
                           "refunds": t["cash_refunds"],
                           "cash_in": t["cash_in"], "cash_out": t["cash_out"]},
                 "net_sales": t["net_sales"], "note_needed": abs(diff) > config.CASH_TOLERANCE_PKR,
                 "float_left": min(out(counted), d["opening_float"])}
    waiting = dys.open_bills(c.db, c.branch_id)
    return {**base, "day": {k: d.get(k) for k in ("day_no", "business_date", "opened_at", "opened_by", "opening_float")},
            "totals": shown, "count": count, "unpaid": waiting["unpaid"], "partly_paid": waiting["partly_paid"],
            "with_riders": [{"name": r["name"], "cash": r["cash"], "orders": len(r["orders"])}
                            for r in rdr.outstanding(c.db, c.branch_id) if r["cash"]],
            "moves": [{k: m.get(k) for k in ("at", "kind", "amount", "reason", "by", "approved_by")}
                      for m in dys.cash_moves(c.db, d["day_no"])]}


# ---------------------------------------------------------------- customers
def chats(c: Ctx) -> dict:
    rows = [{"sid": x["sid"], "state": x["state"], "picked_by": x.get("picked_by"), "minutes": x["waiting_minutes"],
             "name": (x.get("customer") or {}).get("name") or "Customer", "reason": x.get("reason")}
            for x in lch.open_chats(c.db, c.branch_id)]
    sid, chat = c.q.get("sid"), None
    if sid and any(r["sid"] == sid for r in rows):
        d = lch.chat_for_staff(c.db, sid)
        live = d["live"]
        who = live.get("customer") or {}
        chat = {"sid": sid, "name": who.get("name") or "Customer", "phone": who.get("phone_masked"),
                "branch": live.get("branch_name"), "reason": live.get("reason"), "orders": d["orders"], "before": d["before"],
                "cart": [{"qty": ln["qty"], "name": ln.get("item_name") or ln["menu_id"]} for ln in d["cart"].get("lines") or []],
                "messages": [{k: m.get(k) for k in ("from", "name", "text", "at")} for m in d["messages"]]}
    return {"on": config.LIVE_CHAT_ENABLED, "wait_minutes": config.LIVE_CHAT_WAIT_MINUTES, "rows": rows, "chat": chat}


def chat_history(c: Ctx) -> dict:
    rows = lch.history(c.db, search=c.q.get("search") or None, staff_only=c.q.get("staff") == "1")
    sid, chat = c.q.get("sid"), None
    if sid and any(r["sid"] == sid for r in rows):
        d = lch.chat_for_staff(c.db, sid, full=True)
        late = [] if d["live"].get("folded") else d["messages"]          # folded = already in the history above
        chat = {"orders": d["orders"], "messages": [{"from": m.get("from"), "text": m["text"]} for m in d["before"] + late]}
    return {"rows": [{k: r.get(k) for k in ("sid", "updated_at", "messages", "staff", "first")} for r in rows], "chat": chat,
            "keep_hours": config.CHAT_SESSION_TTL_HOURS}


def complaints(c: Ctx) -> dict:
    show = {"open": [cmp.OPEN, cmp.IN_PROGRESS], "resolved": [cmp.RESOLVED]}.get(c.q.get("show") or "open")
    rows = []
    for x in cmp.list_complaints(c.db, branch_id=c.branch_id, statuses=show):
        try:
            o = svc.get_order(c.db, x["order_no"])
            order = {"type": o["order_type"], "status_text": svc.status_label(o), "total": o["total_pkr"],
                     "rider": (o.get("rider") or {}).get("name"),
                     "items": ", ".join(f"{ln['qty']} × {ln['item_name']}" for ln in o["lines"])}
        except svc.OrderError:
            order = None
        rows.append({"no": x["complaint_no"], "order_no": x["order_no"], "kind": cmp.KINDS.get(x["kind"], x["kind"]),
                     "status": x["status"], "status_text": cmp.STATUS_LABELS[x["status"]], "source": x["source"],
                     "customer": (x.get("customer") or {}).get("name"), "text": x["text"], "created_at": x["created_at"],
                     "age": svc.minutes_since(x["created_at"], c.now), "notes": x.get("notes") or [],
                     "resolution": x.get("resolution"), "order": order})
    return {"rows": rows, "max_credit": config.COMPLAINT_MAX_CREDIT_PKR,
            "week": cmp.counts(c.db, c.branch_id, (c.now - timedelta(days=7)).isoformat())}


def ratings(c: Ctx) -> dict:
    mine, days = c.my_branches(), int(c.q.get("days") or 30)
    s = rtg.stats(c.db, branch_ids=list(mine) if c.q.get("all") == "1" else [c.branch_id], days=days, now_fn=lambda: c.now)
    return {"total": s["total"], "dishes": s["dishes"], "public": mnu.show_ratings(c.db), "public_min": config.RATING_PUBLIC_MIN,
            "ask_minutes": config.RATING_ASK_MINUTES,
            "branches": [{**b, "name": mine.get(b["branch_id"], b["branch_id"])} for b in s["branches"]],
            "recent": [{"order_no": r["_id"], "at": r["created_at"], "food": r["food"], "service": r.get("service"),
                        "comment": r.get("comment"), "customer": (r.get("customer") or {}).get("name"), "low": r["low"],
                        "complaint_no": r.get("complaint_no"), "source": r["source"]} for r in s["recent"][:100]]}


def loyalty(c: Ctx) -> dict:
    o = loy.overview(c.db, int(c.q.get("days") or 30), now_fn=lambda: c.now)
    member = None
    if c.q.get("phone"):
        m = loy.find_member(c.db, c.q["phone"])
        member = {"name": m["name"], "points": m["points"],
                  "history": [{"at": h["at"], "what": loy.KIND_LABELS.get(h["kind"], h["kind"]), "points": h["points"],
                               "ref": h.get("order_no") or h.get("bill_no"), "by": h["by"]} for h in loy.history(c.db, m["phone"])]}
    return {**{k: o[k] for k in ("members", "owed", "given", "used", "bonus")}, "on": loy.is_on(c.db), "rows": loy.top_members(c.db),
            "member": member, "extra": rwd.overview(c.db, int(c.q.get("days") or 30), c.now),
            "rules": {"pkr_per_point": config.LOYALTY_PKR_PER_POINT, "min_points": config.LOYALTY_MIN_POINTS,
                      "max_percent": config.LOYALTY_MAX_PERCENT, "bonus_every": config.LOYALTY_BONUS_EVERY,
                      "bonus_points": config.LOYALTY_BONUS_POINTS, "bonus_min": config.LOYALTY_BONUS_MIN_ORDER_PKR}}


def suggestions(c: Ctx) -> dict:
    """Customers > Suggestions: what guests wrote in the suggestion box."""
    show = c.q.get("show") if c.q.get("show") in ("new", "done", "all") else "new"
    names = {b["_id"]: b["branch_name"] for b in c.db["branches"].find({}, {"branch_name": 1})}
    return {"rows": [{"id": s["_id"], "text": s["text"], "phone": s.get("phone"), "branch": names.get(s.get("branch_id")), "at": s["created_at"],
                      "status": s["status"], "done_by": s.get("done_by"), "done_at": s.get("done_at")}
                     for s in sgs.rows(c.db, c.branch_id, show=show)], "waiting": sgs.waiting(c.db, c.branch_id)}


def stand(c: Ctx) -> dict:
    """Store settings > QR stand: the card for the counter and what its page shows."""
    s = hbs.get(c.db, c.branch_id)
    return {"branch": c.my_branches()[c.branch_id], "url": hbs.link(s), "loyalty_on": loy.is_on(c.db), "bonus_every": config.LOYALTY_BONUS_EVERY,
            "bonus_points": config.LOYALTY_BONUS_POINTS,
            **{k: s.get(k) or "" for k in ("wifi_name", "wifi_password", "instagram", "google_review")}, "wifi_on": bool(s.get("wifi_on"))}


def customers(c: Ctx) -> dict:
    return {"rows": [{k: r.get(k) for k in ("phone", "name", "created_at", "last_login_at", "addresses", "orders", "locked_until")}
                     for r in cus.list_accounts(c.db, c.q.get("search") or None)]}


def customer(c: Ctx) -> dict:
    """One customer: what they spent, their points, addresses and last orders (all branches: an account belongs to no branch)."""
    doc = c.db["customers"].find_one({"_id": str(c.q.get("phone") or "")}, {"name": 1, "addresses": 1})
    if doc is None:
        raise DashError("This account was not found.", 404)
    phone = doc["_id"]
    done = {"customer_account": phone, "status": svc.COMPLETED}
    spent = sum((money(o.get("total_pkr")) for o in c.db["orders"].find(done, {"total_pkr": 1})), money(0))
    count = c.db["orders"].count_documents(done)
    last = c.db["orders"].find({"customer_account": phone}).sort([("created_at", -1), ("_id", -1)]).limit(3)
    return {"phone": phone, "spent": out(spent), "completed": count, "average": out(spent / count) if count else 0,
            "points": loy.balance(c.db, phone),
            "addresses": [{k: a.get(k) for k in ("label", "address", "landmark", "area")} for a in doc.get("addresses") or []],
            "last": [{"no": o["_id"], "at": o.get("created_at"), "branch": o.get("branch_name"), "type": o["order_type"],
                      "status": o["status"], "status_text": svc.status_label(o), "total": o["total_pkr"],
                      "items": ", ".join(f"{ln['qty']} x {ln['item_name']}" for ln in o["lines"])} for o in last]}


def _lead_rows(c: Ctx) -> list:
    q = c.q
    return mkt.leads(c.db, consent=q.get("consent") or "yes", source=q.get("source") or None, branch_id=q.get("branch") or None,
                     since=q.get("since") or None, ordered_within_days=int(q["days"]) if q.get("days") else None,
                     now_fn=lambda: c.now)


def leads(c: Ctx) -> dict:
    names = {b["_id"]: b["branch_name"] for b in c.db["branches"].find({}, {"branch_name": 1})}
    return {**{k: v for k, v in mkt.counts(c.db).items() if k in ("yes", "no")}, "sources": mkt.SOURCES, "branches": names,
            "rows": [{"name": r["name"], "phone": r["phone_masked"], "ok": r["ok"], "since": (r["at"] or "")[:10],
                      "source": mkt.SOURCES.get(r["source"], r["source"]), "orders": r["orders"], "last_order": r["last_order"],
                      "branch": names.get(r["last_branch"], "")} for r in _lead_rows(c)]}


# ---------------------------------------------------------------- stock
def stock(c: Ctx) -> dict:
    v = inv.stock_view(c.db, c.branch_id)
    moves = None
    if c.q.get("ingredient"):
        moves = [{"date": m["movement_date"], "type": m["movement_type"].replace("_", " ").capitalize(), "change": m.get("qty_signed"),
                  "unit": m.get("unit"), "ref": m.get("reference") or m["movement_id"], "reason": m.get("reason"), "by": m.get("by"),
                  "approved_by": m.get("approved_by")}
                 for m in inv.list_movements(c.db, c.branch_id, ingredient_id=c.q["ingredient"], limit=100)]
    return {**v, "dishes": inv.affected_dishes(c.db, c.branch_id), "moves": moves, "waste_reasons": list(inv.WASTE_REASONS),
            "adjust_reasons": list(inv.ADJUST_REASONS), "approval_above": config.INV_APPROVAL_PKR}


def purchasing(c: Ctx) -> dict:
    pos = inv.list_pos(c.db, c.branch_id, statuses=inv.PO_OPEN)
    receive = c.may("inventory.receive")
    return {"suggestions": inv.suggestions(c.db, c.branch_id) if c.may("purchasing.manage") else [],
            "orders": [{**p, "text": inv.po_text(p) if p["status"] != inv.DRAFT else None} for p in pos],
            "suppliers": [{"id": s["_id"], "name": s["supplier_name"]} for s in c.db["suppliers"].find().sort("supplier_name")]
            if receive else [],
            "ingredients": [{"id": r["ingredient_id"], "name": r["name"], "unit": r["unit"], "unit_cost": r["unit_cost"]}
                            for r in sorted(inv.stock_view(c.db, c.branch_id)["rows"], key=lambda r: r["name"])] if receive else [],
            "deliveries": [{"no": d["delivery_no"], "date": d["business_date"], "supplier": d.get("supplier_name"),
                            "po_no": d.get("po_no"), "items": len(d["lines"]), "value": d["total_value"], "by": d["received_by"]}
                           for d in inv.list_deliveries(c.db, c.branch_id, limit=15)]}


def stock_count(c: Ctx) -> dict:
    """A blind count: the people counting never get the expected amounts, only a manager's review shows them."""
    now = inv.open_count(c.db, c.branch_id)
    past = [{"no": x["count_no"], "date": x["business_date"], "category": x.get("category"), "status": x["status"],
             "approved_by": x.get("approved_by"), "net_value": x.get("net_value")}
            for x in inv.list_counts(c.db, c.branch_id, limit=10) if x["status"] != inv.COUNT_OPEN]
    if not now:
        return {"count": None, "categories": inv.stock_view(c.db, c.branch_id)["categories"], "past": past, "review": None}
    return {"count": {"no": now["count_no"], "category": now["category"], "by": now["started_by"], "at": now["started_at"],
                      "done": now["counted_lines"],
                      "lines": [{"id": ln["ingredient_id"], "name": ln["name"], "unit": ln["unit"],
                                 "category": ln["category"] or "Other", "counted": ln.get("counted")} for ln in now["lines"]]},
            "review": inv.review_count(c.db, now["count_no"]) if c.may("inventory.approve") else None, "past": past}


# ---------------------------------------------------------------- reports
def reports(c: Ctx) -> dict:
    q, today_ = c.q, c.now.date()
    everywhere = q.get("scope") == "all"
    if everywhere and c.me.get("branch_ids"):
        raise DashError("Your account is not set up for all branches.", 403)
    name, branch = q.get("name") or "sales", None if everywhere else c.branch_id
    r = rpt.run(c.db, name, branch_id=branch, date_from=q.get("from") or (today_ - timedelta(days=6)).isoformat(),
                date_to=q.get("to") or today_.isoformat())
    before = top = None
    if name == "sales":                                               # the same number of days just before
        start, end = date.fromisoformat(r["from"]), date.fromisoformat(r["to"])
        length = (end - start).days + 1
        p = rpt.sales(c.db, branch_id=branch, date_from=(start - timedelta(days=length)).isoformat(),
                      date_to=(start - timedelta(days=1)).isoformat())
        before = {"from": p["from"], "to": p["to"], "totals": {k: p["totals"][k] for k in ("net_sales", "bills_paid", "average_bill")}}
        top = rpt.items(c.db, branch_id=branch, date_from=r["from"], date_to=r["to"], limit=5)["rows"]
    return {**r, "names": rpt.REPORTS, "before": before, "top": top, "still_open": r.get("to") == today_.isoformat()}


def pairings(c: Ctx) -> dict:
    doc = prs.get(c.db, c.branch_id, refresh=False) or prs.count(c.db, c.branch_id)
    return {"orders": doc["orders"], "pairs": len(doc["pairs"]), "days": doc["days"], "at": doc["computed_at"],
            "enough": prs.enough_data(doc), "needed": config.PAIRINGS_MIN_ORDERS, "on": config.PAIRINGS_ENABLED,
            "min_together": config.PAIRINGS_MIN_TOGETHER, "rows": prs.report(doc, Catalog(c.db), ids=True)}


def questions(c: Ctx) -> dict:
    return {"rows": ast.recent(c.db, c.me, c.branch_id)}


def activity_log(c: Ctx) -> dict:
    day_, rows = c.q.get("day") or c.now.date().isoformat(), []
    for prefix in ACTIVITY_GROUPS.get(c.q.get("group") or "", (None,)):
        rows += activity.search(c.db, action=prefix, date_from=day_, date_to=day_, limit=1000)
    rows = [{k: r.get(k) for k in ("at", "by", "what", "ref", "detail", "action")} for r in rows
            if r.get("branch_id") in (c.branch_id, None)]
    return {"day": day_, "rows": sorted(rows, key=lambda r: r["at"], reverse=True)}


# ---------------------------------------------------------------- store settings
def menu(c: Ctx) -> dict:
    items = sorted(Catalog(c.db).items(), key=lambda i: (str(i.get("category") or ""), str(i.get("item_name"))))
    pictures = ImageStore(c.db)
    links, real = pictures.links(), pictures.real()
    return {"show_soon": mnu.show_coming_soon(c.db), "dishes": [
                {**d, "image": links.get(d["id"]), "built_in": d["name"].lower() in OUR_PHOTOS and "?v=" not in (links.get(d["id"]) or ""),
                 "real_photo": d["id"] in real or d["name"].lower() in OUR_PHOTOS} for d in mad.list_dishes(c.db, c.branch_id)],
            "branches": [{"id": k, "name": v} for k, v in c.my_branches().items()], "all_branches": not c.me.get("branch_ids"),
            "categories": [{"id": x["_id"], "name": x["category_name"]} for x in Catalog(c.db).categories() if (x.get("status") or "Active") == "Active"],
            "ingredients": [{"id": x["_id"], "name": x["ingredient_name"], "unit": x.get("unit") or ""}
                            for x in c.db["ingredients"].find({}, {"ingredient_name": 1, "unit": 1}).sort("ingredient_name", 1)],
            "soon": [{"name": i.get("item_name"), "category": i.get("category") or i.get("category_id"),
                      "price": i.get("base_price_pkr"), "status": i.get("catalog_status") or "Draft"}
                     for i in items if mnu.is_coming_soon(i)]}


def expenses(c: Ctx) -> dict:
    return {**exp.overview(c.db, c.branch_id, c.q.get("month"), c.now), "categories": list(exp.CATEGORIES), "paid_from": exp.PAID_FROM,
            "today": c.now.date().isoformat(), "day_open": bool(dys.current_day(c.db, c.branch_id))}


def salaries(c: Ctx) -> dict:
    return {**prl.overview(c.db, c.branch_id, c.q.get("month"), c.now), "kinds": prl.KINDS, "paid_from": exp.PAID_FROM,
            "this_month": c.now.date().isoformat()[:7], "day_open": bool(dys.current_day(c.db, c.branch_id))}


def profit(c: Ctx) -> dict:
    branch = None if c.q.get("all") and not c.me.get("branch_ids") else c.branch_id
    return {**prf.month(c.db, branch, c.q.get("month"), c.now), "months": prf.several(c.db, branch, c.now), "all_branches": not c.me.get("branch_ids"),
            "this_month": c.now.date().isoformat()[:7]}


def promos(c: Ctx) -> dict:
    mine = c.my_branches()
    return {"rows": [r for r in prm.overview(c.db, c.now) if not r["branch_ids"] or set(r["branch_ids"]) & set(mine)], "types": prm.TYPES,
            "all_branches": not c.me.get("branch_ids"), "most_percent": prm.MAX_PERCENT}


def tax(c: Ctx) -> dict:
    return txi.overview(c.db, c.branch_id)


def banners(c: Ctx) -> dict:
    """Store settings > Banners: this branch's banners, and what they can open."""
    cat = Catalog(c.db)
    names = {i["menu_id"]: i["item_name"] for i in cat.items()}
    return {"rows": [{"id": b["_id"], "title": b["title"], "text": b.get("text") or "", "link": b["link"]["kind"] or "",
                      "dish_id": b["link"]["id"] or "", "dish": names.get(b["link"]["id"]), "on": b["on"], "until": b.get("until") or "",
                      "over": bool(b.get("until") and b["until"] < c.now.date().isoformat()), "everywhere": not b["branch_ids"],
                      "image": bnr.photo_url(b)} for b in bnr.rows(c.db, c.branch_id)],
            "show_deals": mnu.show_deal_banners(c.db), "all_branches": not c.me.get("branch_ids"), "most": bnr.MAX_BANNERS,
            "shown": [{"title": x["title"], "deal": x["image"] is None} for x in bnr.for_customers(c.db, cat, c.branch_id, c.now)],
            "dishes": [{"id": d["id"], "name": d["name"]} for d in mad.list_dishes(c.db, c.branch_id) if d["on"] and not d["draft"]]}


def room_prices(c: Ctx) -> dict:
    rsv.ensure_tables(c.db)
    doc = c.db[rms.SETTINGS].find_one({"_id": c.branch_id}) or {}
    tables = rsv.list_tables(c.db, c.branch_id)
    return {"rooms": [{**r, "tables": [t["table_no"] for t in tables if t.get("area") == r["area"]]} for r in rms.get(c.db, c.branch_id)],
            "tables": [{"no": t["table_no"], "label": t["label"], "area": t.get("area")} for t in tables], "most": rms.MAX_ROOMS,
            "most_percent": rms.MAX_PERCENT, "updated_at": doc.get("rooms_at"), "updated_by": doc.get("rooms_by")}


def bill_share(c: Ctx) -> dict:
    """The bill as a WhatsApp message, and the link that opens WhatsApp with it. Staff press Send themselves."""
    b = bil.get_bill(c.db, c.q.get("bill_no"))
    if b["branch_id"] != c.branch_id:
        raise DashError("That bill belongs to the other branch.", 404)
    known = next((o["customer"]["phone"] for o in c.db["orders"].find({"_id": {"$in": b["order_nos"]}}, {"customer.phone": 1})
                  if o["customer"].get("phone")), None)
    typed = str(c.q.get("phone") or "")
    phone = svc.normalize_phone(typed) if typed else known
    text = bil.share_text(b)
    return {"known": rdr.local_phone(known) if known else "", "ok": bool(phone), "text": text,
            "link": f"https://wa.me/{phone.lstrip('+')}?text={quote(text)}" if phone else None}


def charge_list(c: Ctx) -> dict:
    return {**chg.get(c.db, c.branch_id), "most": chg.MAX_READY, "most_percent": chg.MAX_PERCENT}


def suppliers(c: Ctx) -> dict:
    return {**sup.overview(c.db, c.branch_id, c.now), "kinds": sup.KINDS, "paid_from": exp.PAID_FROM, "today": c.now.date().isoformat(),
            "day_open": bool(dys.current_day(c.db, c.branch_id))}


def schedule(c: Ctx) -> dict:
    return {**sch.week(c.db, c.branch_id, c.q.get("start"), c.now), "today": c.now.date().isoformat(), "can_edit": c.may("schedule.manage")}


def gift_cards(c: Ctx) -> dict:
    return {**gft.overview(c.db, search=c.q.get("search"), now=c.now), "day_open": bool(dys.current_day(c.db, c.branch_id))}


def monthly_report(c: Ctx) -> dict:
    if c.me.get("branch_ids"):
        raise DashError("This report is about all branches: only somebody who works at all of them may see it.", 403)
    month = exp.month_of(c.q.get("month") or exp.month_before(c.now.date().isoformat()[:7]), c.now)
    return {"month": month, "html": own.page(own.build(c.db, month, c.now))}


def attendance(c: Ctx) -> dict:
    return {**att.sheet(c.db, c.branch_id, c.q.get("date"), c.now), "statuses": att.STATUSES, "today": c.now.date().isoformat()}


def deals(c: Ctx) -> dict:
    cat = Catalog(c.db)
    here, since = cat.branch(c.branch_id), (c.now - timedelta(days=30)).date().isoformat()
    rows = []
    for d in sorted(cat.deals(), key=lambda d: d["_id"]):
        v = dls.view(cat, d, here, c.now)
        rows.append({"id": d["_id"], "name": d["deal_name"], "price": v["price_pkr"], "normal": v["normal_price_pkr"],
                     "status": v["status"], "can_order": v["can_order"], "why_not": v["note"], "when": v["when"],
                     "sold": dls.sales(c.db, d["_id"], since)["qty"], "description": d.get("description"),
                     "items": [{"menu_id": i["menu_id"], "qty": int(i.get("qty") or 1)} for i in d.get("items") or []],
                     "groups": [{"label": g.get("label") or "", "qty": int(g.get("qty") or 1),
                                 "options": [o["menu_id"] for o in g.get("options") or []]} for g in d.get("choice_groups") or []],
                     "branches": str(d.get("branches") or "Both"), "days": d.get("days") or [],
                     "window": str(d.get("service_window") or ""), "valid_until": d.get("valid_until")})
    return {"rows": rows, "days": dls.DAY_LABELS, "statuses": list(dls.STATUSES),
            "branches": [b["branch_name"] for b in cat.branches()],
            "dishes": [{"id": i["menu_id"], "name": i["item_name"],
                        "price": next((b.get("price_pkr") for b in i.get("branches") or [] if b["branch_id"] == c.branch_id),
                                      i.get("base_price_pkr"))} for i in cat.items()]}


def areas(c: Ctx) -> dict:
    check = None
    if c.q.get("address"):
        try:
            a = dlv.quote(c.db, address=c.q["address"], subtotal=int(c.q.get("total") or 0))
            check = {"ok": True, **{k: a.get(k) for k in ("area", "branch_name", "fee_pkr", "free", "eta_minutes", "short_for_min_pkr")},
                     "here": a["branch_id"] == c.branch_id}
        except dlv.DeliveryError as exc:
            check = {"ok": False, "text": str(exc)}
    return {"rows": [{"id": z["zone_id"], "area": z["area"], "aliases": z.get("aliases") or [], "fee": z["fee_pkr"],
                      "min": z.get("min_order_pkr") or 0, "free": z.get("free_above_pkr"), "eta": z.get("eta_minutes"),
                      "active": z.get("active", True), "sample": bool(z.get("sample"))} for z in dlv.list_zones(c.db, c.branch_id)],
            "default_free": config.DELIVERY_FREE_ABOVE_PKR, "check": check, "columns": list(dlv.CSV_COLUMNS)}


def hours(c: Ctx) -> dict:
    h, s = hrs.get_hours(c.db, c.branch_id), hrs.status(c.db, c.branch_id)
    closed = h.get("closed_now") or {}
    return {"text": s["text"], "open": s["open"], "accepting": s["accepting"], "hours_text": hrs.hours_text(h),
            "last_call": config.ORDER_LAST_CALL_MINUTES, "closed_now": closed if closed.get("until", "") > c.now.isoformat() else None,
            "always_open": h.get("always_open", True), "week": h["week"], "days": hrs.DAYS, "day_names": hrs.DAY_NAMES,
            "closed_dates": h.get("closed_dates") or []}


def printing(c: Ctx) -> dict:
    s = pst.get(c.db, c.branch_id)
    paper = s["paper_mm"]
    lines = [{"qty": 2, "item_name": "Chicken Biryani", "line_total_pkr": 840}]
    sample = {"bill_no": "BILL-PREVIEW", "branch_name": "", "created_at": c.now.isoformat(), "customer": "Ali Khan", "lines": lines,
              "subtotal": 840, "tax": 0, "total": 840, "paid": 840, "tips": 0, "balance": 0, "status": bil.PAID, "payments": [],
              "tax_percent": None}
    head = [s["name"], c.my_branches().get(c.branch_id, "")] + [
        x for x in (s["address"], s["phone"] and f"Tel: {s['phone']}", s["ntn"] and f"NTN: {s['ntn']}") if x]
    ticket = {"order_no": "ORD-2026-00042", "order_type": "pickup", "created_at": c.now.isoformat(),
              "customer": {"name": "Ali Khan"}, "lines": lines}
    keep = ("paper_mm", "kitchen_copies", "bill_copies", "auto_print_kitchen", "direct_to_kitchen", "auto_print_bill", "menu_qr", "name", "address", "phone", "ntn",
            "footer", "stations", "updated_at", "updated_by")
    return {**{k: s.get(k) for k in keep}, "logo": (s.get("logo") or {}).get("png_b64"), "limits": pst.TEXT_FIELDS,
            "max_stations": pst.MAX_STATIONS,
            "categories": [x["category_name"] for x in Catalog(c.db).categories() if x.get("category_name")],
            "ticket_preview": tkt.kitchen_ticket(ticket, paper, now_fn=lambda: c.now),
            "bill_preview": bil.receipt_text(sample, for_customer=True, width=tkt.columns(paper), header=head, footer=s["footer"])}


# ---------------------------------------------------------------- admin
def staff(c: Ctx) -> dict:
    return {"users": [{k: u.get(k) for k in ("username", "name", "role", "branch_ids", "active", "last_login_at", "locked_until")}
                      for u in stf.list_users(c.db)],
            "branches": {b["_id"]: b["branch_name"] for b in c.db["branches"].find({}, {"branch_name": 1})},
            "roles": [{"id": r.get("role") or r.get("_id"), "label": r["label"], "permissions": r["permissions"]}
                      for r in stf.list_roles(c.db)],
            "permissions": stf.PERMISSIONS, "min_pin": config.STAFF_MIN_PIN_LENGTH}


def branches(c: Ctx) -> dict:
    rows, today_ = [], c.now.date().isoformat()
    for branch_id, name in c.my_branches().items():
        rsv.ensure_tables(c.db)
        b = c.db["branches"].find_one({"_id": branch_id})
        tables, shop = rsv.list_tables(c.db, branch_id), hrs.status(c.db, branch_id)
        used = [t for t in tables if t.get("active", True)]
        rows.append({"id": branch_id, "name": name, "address": b.get("address_demo"), "accepting": shop["accepting"], "text": shop["text"],
                     "hours": hrs.hours_text(hrs.get_hours(c.db, branch_id)), "day_open": bool(dys.current_day(c.db, branch_id)),
                     "orders_today": c.db["orders"].count_documents({"branch_id": branch_id, "business_date": today_}),
                     "on_sale": c.db["menu_items"].count_documents({"branches": {"$elemMatch": {"branch_id": branch_id,
                                                                                                "enabled_for_order": "Yes"}}}),
                     "areas": sum(bool(z.get("active", True)) for z in dlv.list_zones(c.db, branch_id)),
                     "staff": sum(bool(u.get("active")) and (not u["branch_ids"] or branch_id in u["branch_ids"])
                                  for u in stf.list_users(c.db)),
                     "table_count": len(used), "seats": sum(t["seats"] for t in used),
                     "tables": [{k: t.get(k) for k in ("table_id", "table_no", "label", "seats", "area")} | {"active": t.get("active", True)}
                                for t in tables]})
    return {"rows": rows}


# ---------------------------------------------------------------- Home
def home(c: Ctx) -> dict:
    """Only the numbers this person's role is about. A number that is missing here gets no card on the screen."""
    r, today_ = {}, c.now.date().isoformat()
    if c.me.get("username"):
        r["me"] = att.mine(c.db, c.me, c.now)
        r["me"]["shifts"] = sch.mine(c.db, c.me["username"], c.now)
        r["me"]["branch"] = c.my_branches().get(r["me"].pop("branch_id"))
    if c.may("orders.accept", "kitchen.update", "orders.view", "orders.handover"):
        rows = [order_out(c, o) for o in svc.list_orders(c.db, branch_id=c.branch_id, statuses=svc.OPEN_STATUSES, limit=500)]
        by = {s: [o for o in rows if o["status"] == s] for s in svc.OPEN_STATUSES}
        if c.may("orders.accept"):
            r["new"] = {"count": len(by[svc.PENDING]), "oldest": max((o["age"] or 0 for o in by[svc.PENDING]), default=0)}
        if c.may("kitchen.update"):
            late = [o["cooking"] - o["estimate"] for o in by[svc.CONFIRMED] if o["estimate"] and (o["cooking"] or 0) > o["estimate"]]
            r["late"] = {"count": len(late), "longest": max(late, default=0)}
        if c.may("kitchen.update", "orders.view"):
            r["cooking"] = len(by[svc.CONFIRMED])
        if c.may("kitchen.update", "orders.handover"):
            r["ready"] = len(by[svc.READY])
        if c.may("orders.handover"):
            r["out"] = len(by[svc.OUT_FOR_DELIVERY])
    if c.may("orders.view"):
        done = svc.list_orders(c.db, branch_id=c.branch_id, business_date=today_, statuses=[svc.COMPLETED], limit=1000)
        r["completed"] = len(done)
        types, dishes = {}, Counter()
        for o in done:
            kind = (o.get("partner") or {}).get("id") or o["order_type"]
            t = types.setdefault(kind, {"type": kind, "orders": 0, "sales": 0})
            t["orders"] += 1
            t["sales"] += o["total_pkr"]
            for ln in o["lines"]:
                dishes[ln["item_name"]] += ln["qty"]
        if c.may("payments.take", "reports.view"):                      # money only for the roles that work with it
            r["sales"] = sum(t["sales"] for t in types.values())
            r["types"] = sorted(types.values(), key=lambda t: -t["sales"])
        if c.may("kitchen.update", "payments.take", "reports.view"):    # what sells is not the work of the others
            r["best"] = [{"dish": k, "sold": v} for k, v in dishes.most_common(5)]
    if c.may("reservations.manage", "floor.manage"):
        rows = rsv.list_reservations(c.db, branch_id=c.branch_id, date=today_, statuses=[rsv.BOOKED, rsv.SEATED])
        nxt = min((x["time"] for x in rows if x["status"] == rsv.BOOKED and x["time"] >= f"{c.now:%H:%M}"), default=None)
        if c.may("floor.manage"):
            r["calls"] = len(tac.open_requests(c.db, c.branch_id))
        r["bookings"] = {"count": len(rows), "seated": sum(x["status"] == rsv.SEATED for x in rows), "next": nxt}
    if c.may("bills.manage"):
        rows = bil.list_bills(c.db, branch_id=c.branch_id, statuses=list(bil.OPEN_BILL_STATUSES))
        r["unpaid"] = {"count": len(rows), "amount": sum(b.get("balance") or 0 for b in rows)}
    if c.may("chats.reply") and config.LIVE_CHAT_ENABLED:
        r["chats"] = sum(x["state"] == lch.WAITING for x in lch.open_chats(c.db, c.branch_id))
    if c.may("complaints.manage"):
        r["complaints"] = c.db["complaints"].count_documents({"branch_id": c.branch_id, "status": cmp.OPEN})
        r["suggestions"] = sgs.waiting(c.db, c.branch_id)
    if c.may("ratings.view"):
        t = rtg.stats(c.db, branch_ids=[c.branch_id], days=7, now_fn=lambda: c.now)["total"]
        r["rating"] = {"food": t["food"], "ratings": t["ratings"]}
    if c.may("inventory.view"):
        v = inv.stock_view(c.db, c.branch_id)
        r["stock"] = {"low": v["totals"]["reorder"], "out": v["totals"]["out"],
                      "rows": [{"name": x["name"], "left": x["available"], "unit": x["unit"], "out": x["status"] == inv.OUT}
                               for x in v["rows"] if x["status"] != inv.OK][:5]}
    return r


def trends(c: Ctx) -> dict:
    """Home's sales chart: completed orders of the last 7 days next to the 7 days before, and today against the same
    weekday last week up to this time. Counted like "Sales today", so the numbers on Home agree with each other."""
    today_ = c.now.date()
    days = [(today_ - timedelta(days=n)).isoformat() for n in range(13, -1, -1)]
    sales, same = dict.fromkeys(days, 0), {"sales": 0, "completed": 0}
    last_week = days[6]                                                                   # seven days ago
    for o in c.db["orders"].find({"branch_id": c.branch_id, "status": svc.COMPLETED,
                                  "business_date": {"$gte": days[0], "$lte": days[-1]}},
                                 {"business_date": 1, "total_pkr": 1, "status_history": 1}):
        sales[o["business_date"]] += o["total_pkr"]
        done = next((h["at"] for h in reversed(o.get("status_history") or []) if h["status"] == svc.COMPLETED), "")
        if o["business_date"] == last_week and done <= (c.now - timedelta(days=7)).isoformat():
            same = {"sales": same["sales"] + o["total_pkr"], "completed": same["completed"] + 1}
    return {"days": [{"date": d, "sales": sales[d], "before": sales[b]} for b, d in zip(days[:7], days[7:])],
            "last_week": {"date": last_week, **same}}


def frame(c: Ctx) -> dict:
    """The top bar and the menu's small numbers; asked for again every few seconds."""
    shop, d = hrs.status(c.db, c.branch_id), dys.current_day(c.db, c.branch_id)
    opened = datetime.fromisoformat(d["opened_at"]) if d else None
    badges = {}
    if c.may("orders.accept"):
        badges["new-orders"] = c.db["orders"].count_documents({"branch_id": c.branch_id, "status": svc.PENDING})
    if c.may("chats.reply") and config.LIVE_CHAT_ENABLED:
        badges["chats"] = sum(x["state"] == lch.WAITING for x in lch.open_chats(c.db, c.branch_id))
    if c.may("floor.manage"):
        badges["floor"] = len(tac.open_requests(c.db, c.branch_id))
    if c.may("complaints.manage"):
        badges["complaints"] = c.db["complaints"].count_documents({"branch_id": c.branch_id, "status": cmp.OPEN})
        badges["suggestions"] = sgs.waiting(c.db, c.branch_id)
    return {"accepting": shop["accepting"], "shop_text": shop["text"], "badges": badges, "now": c.now.isoformat(),
            "day": {"opened_at": d["opened_at"], "minutes": int((c.now - opened).total_seconds() // 60)} if d else None,
            "start_day_first": starts_day_first(c)}


def starts_day_first(c: Ctx) -> bool:
    """A cashier before Start Day: they may start the day, and nothing else yet."""
    return (c.may("day.start") and not c.may("day.manage") and not dys.ready_for_orders(c.db, c.branch_id))


# name in the address: (function, the permissions of which ANY ONE is enough; () = everybody who is logged in)
SCREENS = {
    "home": (home, ()), "trends": (trends, ("reports.view",)),
    "board": (board, ("orders.accept", "kitchen.update", "orders.handover", "orders.create")),
    "order-form": (order_form, ("orders.create",)), "order-customer": (order_customer, ("orders.create",)),
    "expenses": (expenses, ("expenses.manage",)), "salaries": (salaries, ("payroll.manage",)), "profit": (profit, ("profit.view",)),
    "suggestions": (suggestions, ("complaints.manage",)), "stand": (stand, ("store.manage",)),
    "promos": (promos, ("store.manage",)), "tax": (tax, ("tax.manage",)),
    "banners": (banners, ("store.manage",)), "charges": (charge_list, ("charges.manage",)),
    "rooms": (room_prices, ("charges.manage",)), "bill-share": (bill_share, ("bills.manage",)),
    "suppliers": (suppliers, ("suppliers.pay",)), "schedule": (schedule, ("schedule.manage", "attendance.manage")),
    "gift-cards": (gift_cards, ("giftcards.sell",)), "monthly-report": (monthly_report, ("owner.report",)),
    "attendance": (attendance, ("attendance.manage",)),
    "raast": (raast_code, ("bills.manage",)), "payments": (payments, ("raast.manage",)),
    "new-orders": (new_orders, ("orders.accept",)), "kitchen": (kitchen, ("kitchen.update",)),
    "handover": (handover, ("orders.handover",)), "riders": (riders, ("payments.take", "riders.manage")),
    "today": (today, ("orders.view",)), "floor": (floor, ("floor.manage",)), "table-qr": (table_qr, ("floor.manage",)),
    "search": (search, ("orders.view",)), "customer": (customer, ("customers.manage",)),
    "questions": (questions, ("assistant.use",)), "branches": (branches, ("branches.manage",)),
    "tables": (table_choices, ("floor.manage", "reservations.manage")), "reservations": (reservations, ("reservations.manage",)),
    "bills": (bills, ("bills.manage",)), "bill": (bill, ("bills.manage",)), "day": (day, ("day.manage",)),
    "chats": (chats, ("chats.reply",)), "chat-history": (chat_history, ("chats.view",)),
    "complaints": (complaints, ("complaints.manage",)), "ratings": (ratings, ("ratings.view",)),
    "loyalty": (loyalty, ("loyalty.view",)), "customers": (customers, ("customers.manage",)), "leads": (leads, ("leads.view",)),
    "stock": (stock, ("inventory.view",)), "purchasing": (purchasing, ("purchasing.manage", "inventory.receive")),
    "stock-count": (stock_count, ("inventory.count",)), "reports": (reports, ("reports.view",)),
    "pairings": (pairings, ("reports.view",)), "activity": (activity_log, ("activity.view",)),
    "menu": (menu, ("store.manage",)), "deals": (deals, ("store.manage",)), "areas": (areas, ("store.manage",)),
    "hours": (hours, ("store.manage",)), "printing": (printing, ("printing.manage",)), "staff": (staff, ("staff.manage",)),
}
