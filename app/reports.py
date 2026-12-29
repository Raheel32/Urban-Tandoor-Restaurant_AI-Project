"""
REPORTS - read-only numbers for managers, worked out from the data the other services already save. Nothing here writes.

Every report takes the same filters:  branch_id (None = all branches), date_from and date_to (YYYY-MM-DD, both included;
default = the last 7 days up to today). Every report returns {"rows": [...], "totals": {...}} (plus extra lists for a few),
and to_csv(rows) turns any list of rows into a CSV file for Excel / Google Sheets.

    sales(...)          per day: bills paid, cash / card / online, refunds, net sales, tips, discounts   (from bills)
    items(...)          best sellers: quantity, revenue, number of orders                               (from orders)
    slow_items(...)     the dishes you can order that sold the LEAST (or nothing) in the dates, with when they last sold
    orders(...)         per order type: count, completed, rejected, cancelled, average value, kitchen and delivery times
    busy(...)           busiest hours of the day and days of the week: orders, sales and guests seated
    reservations(...)   per day: bookings, walk-ins, covers, no-shows, cancellations, no-show rate
    approvals(...)      every discount and void with who did it and who approved it (+ totals per approver)
    days(...)           Day Close history: expected vs counted cash, over/short, to bank
    staff(...)          per person: payments taken, tips, discounts and voids approved, actions in the activity log
    stock(...)          stock value now, per category: items, value, low and out-of-stock counts      (dates not used)
    wastage(...)        wastage and corrections in the dates: per reason and per ingredient, with their value
    purchases(...)      deliveries in the dates: per supplier, with value, and what is still on order
    usage(...)          ingredients used by completed orders in the dates, with value (= food cost of sales)
    food_cost(...)      per dish: ingredient cost from the recipe at today's stock prices vs. the selling price

How money is counted (same rules as Day Close): a payment counts on the day it was TAKEN, a refund on the day it was
GIVEN, tips are kept apart from sales, and net sales = payments - refunds.
"""
import csv
import io
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

from chatbot.clock import now_pkt
from .money import PAY_METHODS as METHODS, bill_points, money, out

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
REPORTS = {
    "sales": "Sales by day", "items": "Best-selling items", "slow_items": "Slow sellers", "orders": "Orders by type",
    "busy": "Busiest hours and days", "reservations": "Bookings and covers",
    "approvals": "Discounts and voids", "days": "Day Close history", "staff": "Staff summary",
    "stock": "Stock value", "wastage": "Wastage and corrections", "purchases": "Purchases", "usage": "Ingredient usage",
    "food_cost": "Food cost per dish",
}


class ReportError(ValueError):
    pass


# ---------------------------------------------------------------- filters
def period(date_from=None, date_to=None, now_fn=now_pkt) -> tuple:
    """-> (from, to) as YYYY-MM-DD strings. Default: the last 7 days including today. At most 366 days."""
    today = now_fn().date()
    try:
        end = date.fromisoformat(str(date_to)) if date_to else today
        start = date.fromisoformat(str(date_from)) if date_from else end - timedelta(days=6)
    except ValueError:
        raise ReportError("Dates must look like 2026-12-31.")
    if start > end:
        raise ReportError("The start date is after the end date.")
    if (end - start).days > 366:
        raise ReportError("Choose at most one year at a time.")
    return start.isoformat(), end.isoformat()


def _in(iso_text, start: str, end: str) -> bool:
    return bool(iso_text) and start <= str(iso_text)[:10] <= end


def _branch(query: dict, branch_id) -> dict:
    if branch_id:
        query["branch_id"] = branch_id
    return query


def _days(start: str, end: str) -> list:
    d, last, out_ = date.fromisoformat(start), date.fromisoformat(end), []
    while d <= last:
        out_.append(d.isoformat())
        d += timedelta(days=1)
    return out_


def _total(rows: list, keys) -> dict:
    return {k: out(sum((money(r[k]) for r in rows), money(0))) for k in keys}


# ---------------------------------------------------------------- sales
def sales(db, *, branch_id=None, date_from=None, date_to=None, now_fn=now_pkt) -> dict:
    start, end = period(date_from, date_to, now_fn)
    window = {"$gte": start, "$lt": f"{end}T99"}
    bills = db["bills"].find(_branch({"$or": [{"payments.at": window}, {"refunds.at": window}, {"paid_at": window}]}, branch_id))
    kinds: dict = {}                                  # the same money again, by dine-in / pickup / delivery
    day = {d: {"date": d, "bills_paid": 0, **{m: money(0) for m in METHODS}, "refunds": money(0), "tips": money(0),
               "discounts": money(0), "points": money(0)} for d in _days(start, end)}
    for b in bills:
        kind = kinds.setdefault(b.get("channel") or " + ".join(b.get("order_types") or []) or "unknown", {"bills_paid": 0, "net_sales": money(0)})
        for p in b.get("payments", []):
            if _in(p["at"], start, end):
                row = day[p["at"][:10]]
                row[p["method"]] += money(p["amount"])
                kind["net_sales"] += money(p["amount"])
                row["tips"] += money(p.get("tip", 0))
        for r in b.get("refunds", []):
            if _in(r["at"], start, end):
                row = day[r["at"][:10]]
                row["refunds"] += money(r["amount"])
                kind["net_sales"] -= money(r["amount"])
                row["tips"] -= money(r.get("tip", 0))
        if b["status"] == "PAID" and _in(b.get("paid_at"), start, end):
            row = day[b["paid_at"][:10]]
            row["bills_paid"] += 1
            kind["bills_paid"] += 1
            row["discounts"] += money((b.get("discount") or {}).get("amount", 0))
            row["points"] += bill_points(b)
    rows = []
    for row in day.values():
        gross = sum((row[m] for m in METHODS), money(0))
        rows.append({"date": row["date"], "bills_paid": row["bills_paid"], **{m: out(row[m]) for m in METHODS},
                     "refunds": out(row["refunds"]), "net_sales": out(gross - row["refunds"]), "tips": out(row["tips"]),
                     "discounts": out(row["discounts"]), "points": out(row["points"])})
    totals = {"bills_paid": sum(r["bills_paid"] for r in rows),
              **_total(rows, (*METHODS, "refunds", "net_sales", "tips", "discounts", "points"))}
    paid_days = [r for r in rows if r["bills_paid"]]
    totals["average_bill"] = out(money(totals["net_sales"]) / totals["bills_paid"]) if totals["bills_paid"] else 0
    totals["best_day"] = max(paid_days, key=lambda r: r["net_sales"])["date"] if paid_days else None
    by_type = [{"type": k.replace("_", "-").capitalize(), "bills_paid": v["bills_paid"], "net_sales": out(v["net_sales"])}
               for k, v in sorted(kinds.items(), key=lambda x: -x[1]["net_sales"]) if v["bills_paid"] or v["net_sales"]]
    return {"from": start, "to": end, "rows": rows, "totals": totals, "by_type": by_type}


# ---------------------------------------------------------------- items and orders
def _sold_orders(db, branch_id, start, end) -> list:
    """Orders that really sold: completed, or paid on a bill (dine-in guests sometimes pay before 'Served' is pressed)."""
    query = _branch({"business_date": {"$gte": start, "$lte": end},
                     "$or": [{"status": "COMPLETED"}, {"payment.status": "paid"}]}, branch_id)
    return [o for o in db["orders"].find(query) if o["status"] not in ("REJECTED", "CANCELLED")]


def items(db, *, branch_id=None, date_from=None, date_to=None, limit: int = 25, now_fn=now_pkt) -> dict:
    start, end = period(date_from, date_to, now_fn)
    found: dict = defaultdict(lambda: {"qty": 0, "revenue": money(0), "orders": set()})
    for o in _sold_orders(db, branch_id, start, end):
        for ln in o["lines"]:
            name = ln["item_name"] + (f" ({ln['size']})" if ln.get("size") and not str(ln["size"]).lower().startswith("regular") else "")
            found[name]["qty"] += ln["qty"]
            found[name]["revenue"] += money(ln.get("line_total_pkr", 0))
            found[name]["orders"].add(o["order_no"])
    total_revenue = sum((v["revenue"] for v in found.values()), money(0))
    rows = [{"item": name, "qty": v["qty"], "revenue": out(v["revenue"]), "orders": len(v["orders"]),
             "share_percent": out(v["revenue"] * 100 / total_revenue) if total_revenue else 0}
            for name, v in found.items()]
    rows.sort(key=lambda r: (-r["revenue"], -r["qty"], r["item"]))
    return {"from": start, "to": end, "rows": rows[:max(1, int(limit))],
            "totals": {"items_sold": sum(v["qty"] for v in found.values()), "revenue": out(total_revenue),
                       "different_items": len(found)}}


def slow_items(db, *, branch_id=None, date_from=None, date_to=None, limit: int = 25, now_fn=now_pkt) -> dict:
    """Dishes customers CAN order (active, switched on for the branch) that sold the least in the dates; zero sales first.
    `last_sold` looks back further than the dates (up to a year) so you can tell "new and slow" from "nobody wants it"."""
    start, end = period(date_from, date_to, now_fn)
    sold: dict = defaultdict(lambda: {"qty": 0, "revenue": money(0)})
    for o in _sold_orders(db, branch_id, start, end):
        for ln in o["lines"]:
            sold[ln.get("menu_id")]["qty"] += ln["qty"]
            sold[ln.get("menu_id")]["revenue"] += money(ln.get("line_total_pkr", 0))
    year_ago = (date.fromisoformat(end) - timedelta(days=365)).isoformat()
    last: dict = {}
    for o in _sold_orders(db, branch_id, year_ago, end):
        for ln in o["lines"]:
            last[ln.get("menu_id")] = max(last.get(ln.get("menu_id"), ""), o["business_date"])
    rows = []
    for item in db["menu_items"].find({"catalog_status": "Active"}).sort("_id"):
        offers = [b for b in item.get("branches", []) if b.get("enabled_for_order") == "Yes"
                  and (not branch_id or b["branch_id"] == branch_id)]
        if not offers:
            continue
        s_ = sold.get(item["_id"], {"qty": 0, "revenue": money(0)})
        rows.append({"dish": item["item_name"], "category": item.get("category") or "", "price": out(money(
                     offers[0].get("price_pkr") or item.get("base_price_pkr") or 0)), "qty": s_["qty"],
                     "revenue": out(s_["revenue"]), "last_sold": last.get(item["_id"]) or "not in the last year"})
    rows.sort(key=lambda r: (r["qty"], r["revenue"], r["dish"]))
    return {"from": start, "to": end, "rows": rows[:max(1, int(limit))],
            "totals": {"dishes_on_menu": len(rows), "not_sold": sum(r["qty"] == 0 for r in rows),
                       "sold_1_to_2": sum(0 < r["qty"] <= 2 for r in rows)}}


def _minutes_between(history: list, first: str, then: str) -> float | None:
    a = next((h["at"] for h in history if h["status"] == first), None)
    b = next((h["at"] for h in history if h["status"] == then and a and h["at"] >= a), None)
    if not a or not b:
        return None
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 60


def orders(db, *, branch_id=None, date_from=None, date_to=None, now_fn=now_pkt) -> dict:
    start, end = period(date_from, date_to, now_fn)
    found = list(db["orders"].find(_branch({"business_date": {"$gte": start, "$lte": end}}, branch_id)))
    rows = []
    for kind, label in (("pickup", "Pickup"), ("dine_in", "Dine-in"), ("delivery", "Delivery")):
        group = [o for o in found if o["order_type"] == kind]
        done = [o for o in group if o["status"] == "COMPLETED"]
        prep = [m for o in group if (m := _minutes_between(o.get("status_history", []), "CONFIRMED", "READY")) is not None]
        accept = [m for o in group if (m := _minutes_between(o.get("status_history", []), "PENDING", "CONFIRMED")) is not None]
        road = [m for o in group if (m := _minutes_between(o.get("status_history", []), "OUT_FOR_DELIVERY", "COMPLETED"))
                is not None]
        rows.append({"order_type": label, "orders": len(group), "completed": len(done),
                     "rejected": sum(o["status"] == "REJECTED" for o in group),
                     "cancelled": sum(o["status"] == "CANCELLED" for o in group),
                     "still_open": sum(o["status"] not in ("COMPLETED", "REJECTED", "CANCELLED") for o in group),
                     "completed_sales": out(sum((money(o["total_pkr"]) for o in done), money(0))),
                     "average_order": out(sum((money(o["total_pkr"]) for o in done), money(0)) / len(done)) if done else 0,
                     "avg_accept_minutes": round(sum(accept) / len(accept), 1) if accept else None,
                     "avg_prep_minutes": round(sum(prep) / len(prep), 1) if prep else None,
                     "avg_delivery_minutes": round(sum(road) / len(road), 1) if road else None,
                     "slowest_prep_minutes": round(max(prep), 1) if prep else None})
    reasons: dict = defaultdict(int)
    for o in found:
        if o["status"] in ("REJECTED", "CANCELLED"):
            note = next((h.get("note") for h in reversed(o.get("status_history", [])) if h["status"] == o["status"]), None)
            reasons[(o["status"].title(), (note or "no reason").split(":")[0])] += 1
    sources: dict = defaultdict(int)
    for o in found:
        sources[o.get("source") or "?"] += 1
    totals = {"orders": len(found), **{k: sum(r[k] for r in rows) for k in ("completed", "rejected", "cancelled", "still_open")},
              "completed_sales": out(sum((money(r["completed_sales"]) for r in rows), money(0)))}
    return {"from": start, "to": end, "rows": rows, "totals": totals,
            "reasons": [{"status": s, "reason": r, "orders": n} for (s, r), n in sorted(reasons.items(), key=lambda x: -x[1])],
            "sources": [{"source": s, "orders": n} for s, n in sorted(sources.items(), key=lambda x: -x[1])]}


def busy(db, *, branch_id=None, date_from=None, date_to=None, now_fn=now_pkt) -> dict:
    """When is the restaurant busiest? Orders PLACED per hour (by the time the customer placed them; rejected and cancelled
    ones count too: that is demand), their completed sales, and guests seated per hour; then the same per weekday with an
    average per day (a range with two Fridays divides Friday by two)."""
    start, end = period(date_from, date_to, now_fn)
    found = list(db["orders"].find(_branch({"business_date": {"$gte": start, "$lte": end}}, branch_id),
                                   {"created_at": 1, "business_date": 1, "status": 1, "total_pkr": 1}))
    guests = list(db["reservations"].find(_branch({"date": {"$gte": start, "$lte": end},
                                                   "status": {"$in": ["SEATED", "COMPLETED"]}}, branch_id),
                                          {"start": 1, "date": 1, "party_size": 1}))
    hours: dict = defaultdict(lambda: {"orders": 0, "sales": money(0), "guests_seated": 0})
    week: dict = defaultdict(lambda: {"orders": 0, "sales": money(0), "guests_seated": 0})
    for o in found:
        row_h, row_d = hours[int(o["created_at"][11:13])], week[date.fromisoformat(o["business_date"]).weekday()]
        for row in (row_h, row_d):
            row["orders"] += 1
            if o["status"] == "COMPLETED":
                row["sales"] += money(o.get("total_pkr", 0))
    for r in guests:
        hours[int(str(r["start"])[11:13])]["guests_seated"] += r["party_size"]
        week[date.fromisoformat(r["date"]).weekday()]["guests_seated"] += r["party_size"]
    rows = []
    if hours:
        for h in range(min(hours), max(hours) + 1):
            v = hours.get(h, {"orders": 0, "sales": money(0), "guests_seated": 0})
            rows.append({"hour": f"{h:02d}:00-{(h + 1) % 24:02d}:00", "orders": v["orders"], "sales": out(v["sales"]),
                         "guests_seated": v["guests_seated"]})
    count = defaultdict(int)
    for d in _days(start, end):
        count[date.fromisoformat(d).weekday()] += 1
    by_weekday = [{"day": WEEKDAYS[w], "days_in_range": count[w], "orders": week[w]["orders"], "sales": out(week[w]["sales"]),
                   "guests_seated": week[w]["guests_seated"], "orders_per_day": round(week[w]["orders"] / count[w], 1),
                   "sales_per_day": out(week[w]["sales"] / count[w])} for w in range(7) if count[w]]
    top_hour = max(rows, key=lambda r: (r["orders"] + r["guests_seated"], r["sales"])) if rows else None
    top_day = max(by_weekday, key=lambda r: (r["orders_per_day"], r["sales_per_day"])) if found else None
    totals = {"orders": len(found), "guests_seated": sum(r["party_size"] for r in guests),
              "busiest_hour": top_hour["hour"] if top_hour else None, "busiest_day": top_day["day"] if top_day else None}
    return {"from": start, "to": end, "rows": rows, "totals": totals, "by_weekday": by_weekday}


# ---------------------------------------------------------------- reservations
def reservations(db, *, branch_id=None, date_from=None, date_to=None, now_fn=now_pkt) -> dict:
    start, end = period(date_from, date_to, now_fn)
    found = list(db["reservations"].find(_branch({"date": {"$gte": start, "$lte": end}}, branch_id)))
    rows = []
    for d in _days(start, end):
        group = [r for r in found if r["date"] == d]
        booked = [r for r in group if r.get("source") != "walk_in"]
        rows.append({"date": d, "bookings": len(booked), "walk_ins": len(group) - len(booked),
                     "covers": sum(r["party_size"] for r in group if r["status"] in ("SEATED", "COMPLETED")),
                     "no_shows": sum(r["status"] == "NO_SHOW" for r in group),
                     "cancelled": sum(r["status"] == "CANCELLED" for r in group),
                     "upcoming": sum(r["status"] == "BOOKED" for r in group)})
    totals = {k: sum(r[k] for r in rows) for k in ("bookings", "walk_ins", "covers", "no_shows", "cancelled", "upcoming")}
    decided = totals["bookings"] - totals["cancelled"] - totals["upcoming"]      # bookings whose guests came or did not
    totals["no_show_rate_percent"] = round(totals["no_shows"] * 100 / decided, 1) if decided else 0
    sources: dict = defaultdict(int)
    for r in found:
        sources[r.get("source") or "?"] += 1
    return {"from": start, "to": end, "rows": rows, "totals": totals,
            "sources": [{"source": s, "bookings": n} for s, n in sorted(sources.items(), key=lambda x: -x[1])]}


# ---------------------------------------------------------------- discounts and voids
def approvals(db, *, branch_id=None, date_from=None, date_to=None, now_fn=now_pkt) -> dict:
    start, end = period(date_from, date_to, now_fn)
    window = {"$gte": start, "$lt": f"{end}T99"}
    rows = []
    for b in db["bills"].find(_branch({"$or": [{"discount.at": window}, {"void.at": window}]}, branch_id)):
        d, v = b.get("discount"), b.get("void")
        if d and _in(d.get("at"), start, end) and b["status"] != "VOID":
            rows.append({"when": d["at"][:16].replace("T", " "), "type": "Discount", "bill_no": b["_id"], "customer": b["customer"],
                         "amount": d["amount"], "reason": d["reason"], "done_by": d.get("by"), "approved_by": d.get("approved_by")})
        if v and _in(v.get("at"), start, end):
            refunded = sum((money(r["amount"]) + money(r.get("tip", 0)) for r in b.get("refunds", [])), money(0))
            rows.append({"when": v["at"][:16].replace("T", " "), "type": "Void", "bill_no": b["_id"], "customer": b["customer"],
                         "amount": out(refunded) if refunded else b["subtotal"], "reason": v["reason"], "done_by": v.get("by"),
                         "approved_by": v.get("approved_by")})
    rows.sort(key=lambda r: r["when"], reverse=True)
    people: dict = defaultdict(lambda: {"discounts": 0, "discount_total": money(0), "voids": 0, "void_total": money(0)})
    for r in rows:
        p = people[r["approved_by"] or "?"]
        if r["type"] == "Discount":
            p["discounts"] += 1
            p["discount_total"] += money(r["amount"])
        else:
            p["voids"] += 1
            p["void_total"] += money(r["amount"])
    by_approver = [{"approved_by": name, "discounts": p["discounts"], "discount_total": out(p["discount_total"]),
                    "voids": p["voids"], "void_total": out(p["void_total"])} for name, p in sorted(people.items())]
    totals = {"discounts": sum(r["type"] == "Discount" for r in rows), "voids": sum(r["type"] == "Void" for r in rows),
              "discount_total": out(sum((money(r["amount"]) for r in rows if r["type"] == "Discount"), money(0))),
              "void_total": out(sum((money(r["amount"]) for r in rows if r["type"] == "Void"), money(0)))}
    return {"from": start, "to": end, "rows": rows, "totals": totals, "by_approver": by_approver}


# ---------------------------------------------------------------- Day Close history
def days(db, *, branch_id=None, date_from=None, date_to=None, now_fn=now_pkt) -> dict:
    start, end = period(date_from, date_to, now_fn)
    query = _branch({"status": "CLOSED", "business_date": {"$gte": start, "$lte": end}}, branch_id)
    rows = [{"day_no": d["day_no"], "date": d["business_date"], "branch": d["branch_name"], "opened_by": d.get("opened_by"),
             "closed_by": d.get("closed_by"), "net_sales": d["totals"]["net_sales"], "tips": d["totals"]["tips"],
             "expected_cash": d["expected_cash"], "counted_cash": d["counted_cash"], "over_short": d["over_short"],
             "to_bank": d["to_bank"], "note": d.get("note") or ""}
            for d in db["day_sessions"].find(query).sort("_id", 1)]
    totals = {"days": len(rows), **_total(rows, ("net_sales", "tips", "over_short", "to_bank")),
              "days_not_balanced": sum(r["over_short"] != 0 for r in rows)}
    return {"from": start, "to": end, "rows": rows, "totals": totals}


# ---------------------------------------------------------------- staff summary
def staff(db, *, branch_id=None, date_from=None, date_to=None, now_fn=now_pkt) -> dict:
    start, end = period(date_from, date_to, now_fn)
    window = {"$gte": start, "$lt": f"{end}T99"}
    people: dict = defaultdict(lambda: {"payments": 0, "taken": money(0), "tips": money(0), "discounts_approved": 0,
                                        "voids_approved": 0, "actions": 0, "logins": 0})
    for b in db["bills"].find(_branch({"$or": [{"payments.at": window}, {"discount.at": window}, {"void.at": window}]}, branch_id)):
        for p in b.get("payments", []):
            if _in(p["at"], start, end):
                row = people[p.get("by") or "?"]
                row["payments"] += 1
                row["taken"] += money(p["amount"])
                row["tips"] += money(p.get("tip", 0))
        if b.get("discount") and _in(b["discount"].get("at"), start, end):
            people[b["discount"].get("approved_by") or "?"]["discounts_approved"] += 1
        if b.get("void") and _in(b["void"].get("at"), start, end):
            people[b["void"].get("approved_by") or "?"]["voids_approved"] += 1
    query = {"at": window}
    if branch_id:
        query["$or"] = [{"branch_id": branch_id}, {"branch_id": None}]
    for a in db["activity_log"].find(query, {"by": 1, "action": 1}):
        if a["by"] in ("system", "customer", "guest") or a["action"].endswith("_failed"):
            continue
        row = people[a["by"]]
        row["logins" if a["action"] == "staff.login" else "actions"] += 1
    rows = [{"person": name, "payments": p["payments"], "amount_taken": out(p["taken"]), "tips_taken": out(p["tips"]),
             "discounts_approved": p["discounts_approved"], "voids_approved": p["voids_approved"], "actions": p["actions"],
             "logins": p["logins"]} for name, p in sorted(people.items())]
    return {"from": start, "to": end, "rows": rows, "totals": {"people": len(rows), **_total(rows, ("amount_taken", "tips_taken"))}}


# ---------------------------------------------------------------- inventory (Phase 5, docs/INVENTORY.md)
def _branches_of(db, branch_id) -> list:
    return [branch_id] if branch_id else [b["_id"] for b in db["branches"].find({}, {"_id": 1})]


def stock(db, *, branch_id=None, date_from=None, date_to=None, now_fn=now_pkt) -> dict:
    from .inventory import stock_view
    start, end = period(date_from, date_to, now_fn)
    groups: dict = defaultdict(lambda: {"items": 0, "value": money(0), "low": 0, "out": 0})
    for b in _branches_of(db, branch_id):
        for r in stock_view(db, b)["rows"]:
            g = groups[r["category"] or "Other"]
            g["items"] += 1
            g["value"] += money(r["value"])
            g["low"] += r["status"] == "REORDER"
            g["out"] += r["status"] == "OUT"
    rows = [{"category": c, "items": g["items"], "value": out(g["value"]), "low": g["low"], "out": g["out"]}
            for c, g in sorted(groups.items(), key=lambda x: -x[1]["value"])]
    totals = {"items": sum(r["items"] for r in rows), **_total(rows, ("value",)), "low": sum(r["low"] for r in rows),
              "out": sum(r["out"] for r in rows)}
    return {"from": start, "to": end, "rows": rows, "totals": totals}


def _movements(db, branch_id, start, end, types) -> list:
    return list(db["stock_movements"].find(_branch({"movement_type": {"$in": list(types)},
                                                    "movement_date": {"$gte": start, "$lte": end}}, branch_id)))


def _names(db) -> dict:
    return {i["_id"]: (i["ingredient_name"], i.get("unit")) for i in db["ingredients"].find({}, {"ingredient_name": 1, "unit": 1})}


def _move_value(m: dict, costs: dict) -> Decimal:
    if m.get("value_pkr") is not None:
        return money(m["value_pkr"])
    return money(costs.get((m["branch_id"], m["ingredient_id"]), 0)) * Decimal(str(m.get("qty_signed") or 0))


def _costs(db) -> dict:
    return {(r["branch_id"], r["ingredient_id"]): r.get("unit_cost_pkr") or 0
            for r in db["branch_stock"].find({}, {"branch_id": 1, "ingredient_id": 1, "unit_cost_pkr": 1})}


def wastage(db, *, branch_id=None, date_from=None, date_to=None, now_fn=now_pkt) -> dict:
    start, end = period(date_from, date_to, now_fn)
    names, costs = _names(db), _costs(db)
    moves = _movements(db, branch_id, start, end, ("WASTAGE", "ADJUSTMENT", "COUNT_ADJUSTMENT"))
    rows = [{"date": m["movement_date"], "type": {"WASTAGE": "Wastage", "ADJUSTMENT": "Correction",
                                                   "COUNT_ADJUSTMENT": "Stock count"}[m["movement_type"]],
             "ingredient": names.get(m["ingredient_id"], (m["ingredient_id"], None))[0], "qty": m.get("qty_signed"),
             "unit": m.get("unit"), "value": out(_move_value(m, costs)), "reason": (m.get("reason") or "").split(":")[0],
             "by": m.get("by"), "approved_by": m.get("approved_by") or ""} for m in moves]
    rows.sort(key=lambda r: (r["date"], r["value"]))
    reasons: dict = defaultdict(lambda: money(0))
    for r in rows:
        if r["type"] == "Wastage":
            reasons[r["reason"]] += money(r["value"])
    waste = [r for r in rows if r["type"] == "Wastage"]
    totals = {"wastage_value": out(-sum((money(r["value"]) for r in waste), money(0))), "wastage_entries": len(waste),
              "corrections_value": out(sum((money(r["value"]) for r in rows if r["type"] != "Wastage"), money(0)))}
    return {"from": start, "to": end, "rows": rows, "totals": totals,
            "by_reason": [{"reason": k, "value": out(-v)} for k, v in sorted(reasons.items(), key=lambda x: x[1])]}


def purchases(db, *, branch_id=None, date_from=None, date_to=None, now_fn=now_pkt) -> dict:
    start, end = period(date_from, date_to, now_fn)
    found = list(db["deliveries"].find(_branch({"business_date": {"$gte": start, "$lte": end}}, branch_id)).sort("_id", 1))
    rows = [{"date": d["business_date"], "delivery_no": d["delivery_no"], "supplier": d.get("supplier_name") or "-",
             "po_no": d.get("po_no") or "", "items": len(d["lines"]), "value": d["total_value"],
             "received_by": d.get("received_by")} for d in found]
    per: dict = defaultdict(lambda: {"deliveries": 0, "value": money(0)})
    for r in rows:
        per[r["supplier"]]["deliveries"] += 1
        per[r["supplier"]]["value"] += money(r["value"])
    open_pos = list(db["purchase_orders"].find(_branch({"status": {"$in": ["APPROVED", "SENT", "PARTIAL"]}}, branch_id)))
    totals = {"deliveries": len(rows), **_total(rows, ("value",)), "open_orders": len(open_pos),
              "open_orders_value": out(sum((money(ln["unit_cost"]) * max(Decimal(str(ln["qty"])) - Decimal(str(ln.get("received_qty") or 0)),
                                                                      Decimal(0))
                                            for p in open_pos for ln in p["lines"]), money(0)))}
    return {"from": start, "to": end, "rows": rows, "totals": totals,
            "by_supplier": [{"supplier": k, "deliveries": v["deliveries"], "value": out(v["value"])}
                            for k, v in sorted(per.items(), key=lambda x: -x[1]["value"])]}


def usage(db, *, branch_id=None, date_from=None, date_to=None, now_fn=now_pkt) -> dict:
    start, end = period(date_from, date_to, now_fn)
    names, costs = _names(db), _costs(db)
    per: dict = defaultdict(lambda: {"qty": Decimal(0), "value": money(0)})
    for m in _movements(db, branch_id, start, end, ("ORDER_CONSUMPTION",)):
        per[m["ingredient_id"]]["qty"] += -Decimal(str(m.get("qty_signed") or 0))
        per[m["ingredient_id"]]["value"] += -_move_value(m, costs)
    rows = [{"ingredient": names.get(i, (i, None))[0], "unit": names.get(i, (i, None))[1],
             "qty_used": float(round(v["qty"], 3)), "value": out(v["value"])}
            for i, v in sorted(per.items(), key=lambda x: -x[1]["value"])]
    cost_of_sales = sum((money(r["value"]) for r in rows), money(0))
    net_sales = money(sales(db, branch_id=branch_id, date_from=start, date_to=end, now_fn=now_fn)["totals"]["net_sales"])
    totals = {"ingredients": len(rows), "cost_of_sales": out(cost_of_sales), "net_sales": out(net_sales),
              "food_cost_percent": out(cost_of_sales * 100 / net_sales) if net_sales else 0}
    return {"from": start, "to": end, "rows": rows, "totals": totals}


def food_cost(db, *, branch_id=None, date_from=None, date_to=None, now_fn=now_pkt) -> dict:
    """Recipe cost (today's stock prices at the branch, or the ingredient list price) vs. the selling price."""
    start, end = period(date_from, date_to, now_fn)
    list_price = {i["_id"]: i.get("unit_cost_pkr") or 0 for i in db["ingredients"].find({}, {"unit_cost_pkr": 1})}
    branch_cost = {k[1]: v for k, v in _costs(db).items() if not branch_id or k[0] == branch_id}
    rows = []
    for item in db["menu_items"].find({"recipe.0": {"$exists": True}}).sort("_id"):
        offer = next((b for b in item.get("branches", []) if b["branch_id"] == branch_id), None) if branch_id else None
        price = money((offer or {}).get("price_pkr") or item.get("base_price_pkr") or 0)
        cost = sum((money(Decimal(str(ln["qty_per_portion"])) * money(branch_cost.get(ln["ingredient_id"],
                                                                                         list_price.get(ln["ingredient_id"], 0))))
                    for ln in item["recipe"]), money(0))
        rows.append({"dish": item["item_name"], "price": out(price), "ingredient_cost": out(cost),
                     "margin": out(price - cost), "food_cost_percent": out(cost * 100 / price) if price else 0})
    rows.sort(key=lambda r: -r["food_cost_percent"])
    priced = [r for r in rows if r["price"]]
    totals = {"dishes": len(rows), "average_food_cost_percent":
              out(sum((money(r["food_cost_percent"]) for r in priced), money(0)) / len(priced)) if priced else 0,
              "above_35_percent": sum(r["food_cost_percent"] > 35 for r in rows)}
    return {"from": start, "to": end, "rows": rows, "totals": totals}


RUN = {"sales": sales, "items": items, "slow_items": slow_items, "orders": orders, "busy": busy, "reservations": reservations,
       "approvals": approvals, "days": days, "staff": staff, "stock": stock, "wastage": wastage, "purchases": purchases,
       "usage": usage, "food_cost": food_cost}


def run(db, name: str, **filters) -> dict:
    if name not in RUN:
        raise ReportError(f"Unknown report '{name}'. Reports: {', '.join(RUN)}.")
    return RUN[name](db, **filters)


def to_csv(rows: list) -> str:
    """Rows (list of dicts) -> CSV text. The columns are the keys of the first row, in order."""
    if not rows:
        return ""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0]), extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()
