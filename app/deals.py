"""
DEALS AND COMBOS - which deals can be ordered right now, what is inside them, and the staff's deal editor. The cart
(chatbot/cart.py) adds a deal as ONE line with its parts; stock is checked for every part through the normal recipes.

    deal = fixed items                         "1 x Chicken Karahi, 4 x Plain Naan"
         + choice groups (optional)            "1 drink: Soft Drink Can / Mint Margarita / Mango Shake"
         + price, branches, days, times, dates, status

* Only APPROVED deals can be ordered. "Draft" deals (the six in the menu file) are shown as planned deals only, as before.
  "Paused" = approved before, switched off for now.
* A deal is orderable at a branch when: approved, offered at that branch, inside its days / time window / dates, and every
  part can be ordered there (dish switched on for ordering, size approved). Stock is checked when it is added to the cart.
* The deals the menu file brings are only a starting point: from now on the Deals screen on the staff page owns them
  (app/ingest.py adds new ones from the file but never overwrites the staff's changes).
* The customer is never switched into a deal without saying yes: suggest.deal_hint() only OFFERS the switch.

See docs/DEALS.md.
"""
import logging
import re
from datetime import date, datetime

from chatbot.clock import in_service_window, now_pkt
from . import activity
from .common import clean, iso

log = logging.getLogger(__name__)

DEALS = "deals"
APPROVED, DRAFT, PAUSED = "Approved", "Draft", "Paused"
STATUSES = (DRAFT, APPROVED, PAUSED)
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_LABELS = {"mon": "Mon", "tue": "Tue", "wed": "Wed", "thu": "Thu", "fri": "Fri", "sat": "Sat", "sun": "Sun"}
WINDOW_RE = re.compile(r"^\s*([01]?\d|2[0-3]):([0-5]\d)\s*[-–]\s*([01]?\d|2[0-3]):([0-5]\d)\s*$")


class DealError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ reading a deal
def get(db, deal_id) -> dict | None:
    return db[DEALS].find_one({"_id": str(deal_id or "").strip().upper()}) if deal_id else None


def at_branch(deal: dict, branch: dict) -> bool:
    """'Both' / 'All' / empty = every branch; otherwise a comma list of branch names or ids."""
    text = str(deal.get("branches") or "").strip()
    if text.lower() in ("", "both", "all", "all branches"):
        return True
    wanted = {w.strip().lower() for w in text.split(",") if w.strip()}
    return branch["_id"].lower() in wanted or branch["branch_name"].lower() in wanted


def when_ok(deal: dict, now: datetime) -> str | None:
    """None if the deal runs now, else why not ('only 12:00-16:00', 'only Fri, Sat', 'ended 2026-12-31')."""
    days = [d for d in deal.get("days") or [] if d in DAYS]
    if days and DAYS[now.weekday()] not in days:
        return "only " + ", ".join(DAY_LABELS[d] for d in days)
    today = now.date().isoformat()
    if deal.get("valid_from") and today < str(deal["valid_from"])[:10]:
        return f"starts {str(deal['valid_from'])[:10]}"
    if deal.get("valid_until") and today > str(deal["valid_until"])[:10]:
        return f"ended {str(deal['valid_until'])[:10]}"
    window = deal.get("service_window")
    if window and str(window).strip().lower() not in ("all", "all day") and in_service_window(window, now) is False:
        return f"only {str(window).split('(')[0].strip()}"
    return None


def choice_groups(deal: dict) -> list:
    return [g for g in deal.get("choice_groups") or [] if g.get("options")]


def parts(deal: dict, choices=None) -> list:
    """Everything inside ONE deal: the fixed items plus one picked option per choice group.
    `choices` = one menu_id per group, in order. A group with a single option needs no choice."""
    out = [{"menu_id": i["menu_id"], "variant_id": i.get("variant_id"), "item_name": i.get("item_name") or i["menu_id"],
            "qty": int(i.get("qty") or 1)} for i in deal.get("items") or [] if int(i.get("qty") or 1) > 0]
    picked = list(choices or [])
    for n, g in enumerate(choice_groups(deal)):
        options = g["options"]
        want = str(picked[n]).strip().upper() if n < len(picked) and picked[n] else None
        if want is None and len(options) == 1:
            want = options[0]["menu_id"]
        found = next((o for o in options if o["menu_id"].upper() == want), None) if want else None
        if found is None:
            names = ", ".join(o.get("item_name") or o["menu_id"] for o in options)
            raise DealError(f"{deal['deal_name']}: choose the {g.get('label') or 'option'} ({names}).")
        out.append({"menu_id": found["menu_id"], "variant_id": found.get("variant_id"),
                    "item_name": found.get("item_name") or found["menu_id"], "qty": int(g.get("qty") or 1)})
    return out


def part_text(p: dict) -> str:
    return f"{p['qty']} x {p['item_name']}"


def normal_price(catalog, part_list: list, branch_id: str | None) -> float:
    """What the same dishes cost on their own at this branch (to show the saving)."""
    total = 0.0
    for p in part_list:
        item = catalog.get(p["menu_id"]) or {}
        offer = next((b for b in item.get("branches", []) if b["branch_id"] == branch_id), {}) if branch_id else {}
        variant = next((v for v in item.get("variants", []) if v["variant_id"] == p.get("variant_id")), {})
        base = item.get("base_price_pkr")
        price = (offer.get("price_pkr") if variant.get("price_pkr") in (None, base) and offer.get("price_pkr") is not None
                 else variant.get("price_pkr")) or base or 0
        total += float(price) * p["qty"]
    return round(total, 2)


def part_problem(catalog, p: dict, branch_id: str) -> str | None:
    """Why this part cannot be ordered at the branch (None = it can)."""
    item = catalog.get(p["menu_id"])
    if item is None:
        return f"{p['item_name']} is no longer on the menu"
    offer = next((b for b in item.get("branches", []) if b["branch_id"] == branch_id), None)
    if offer is None or offer.get("enabled_for_order") != "Yes":
        return f"{item['item_name']} is not available for ordering yet"
    if p.get("variant_id"):
        v = next((v for v in item.get("variants", []) if v["variant_id"] == p["variant_id"]), None)
        if v is None or v.get("approved_for_orders") != "Yes":
            return f"that size of {item['item_name']} is not available for ordering yet"
    return None


def check_orderable(catalog, deal: dict, branch: dict, now: datetime) -> str | None:
    """None if this deal can be ordered at this branch now; else the reason, in words a customer can read."""
    status = deal.get("approval_status") or DRAFT
    if status != APPROVED:
        return "this deal is not on offer yet" if status == DRAFT else "this deal is paused right now"
    if not at_branch(deal, branch):
        return f"this deal is not offered at {branch['branch_name']}"
    why = when_ok(deal, now)
    if why:
        return f"this deal runs {why}"
    every = parts(deal, [o["options"][0]["menu_id"] for o in choice_groups(deal)])   # fixed items + any one option
    for p in every[:len(deal.get("items") or [])]:
        problem = part_problem(catalog, p, branch["_id"])
        if problem:
            return problem
    for g in choice_groups(deal):
        if not any(part_problem(catalog, {**o, "qty": 1, "item_name": o.get("item_name") or o["menu_id"]}, branch["_id"])
                   is None for o in g["options"]):
            return f"none of the {g.get('label') or 'choices'} can be ordered right now"
    return None


def view(catalog, deal: dict, branch: dict | None, now: datetime) -> dict:
    """A deal as the app and the chat show it."""
    sample = parts(deal, [g["options"][0]["menu_id"] for g in choice_groups(deal)])
    normal = normal_price(catalog, sample, branch["_id"] if branch else None)
    price = float(deal.get("deal_price_pkr") or 0)
    why = check_orderable(catalog, deal, branch, now) if branch else "choose a branch first"
    out = {"deal_id": deal["deal_id"], "name": deal["deal_name"], "description": deal.get("description") or "",
           "price_pkr": _num(price), "normal_price_pkr": _num(normal),
           "saving_pkr": _num(max(0.0, normal - price)) if normal else None,
           "includes": [part_text(p) for p in parts(deal, [g["options"][0]["menu_id"] for g in choice_groups(deal)])
                        [:len(deal.get("items") or [])]],
           "choices": [{"label": g.get("label") or "Choice", "qty": int(g.get("qty") or 1),
                        "options": [{"menu_id": o["menu_id"], "name": o.get("item_name") or o["menu_id"]}
                                    for o in g["options"]
                                    if not branch or part_problem(catalog, {**o, "qty": 1, "item_name": o.get("item_name")
                                                                            or o["menu_id"]}, branch["_id"]) is None]}
                       for g in choice_groups(deal)],
           "status": deal.get("approval_status") or DRAFT, "can_order": why is None, "note": why,
           "when": _when_text(deal)}
    return out


def _when_text(deal: dict) -> str | None:
    bits = []
    days = [d for d in deal.get("days") or [] if d in DAYS]
    if days:
        bits.append(", ".join(DAY_LABELS[d] for d in days))
    window = str(deal.get("service_window") or "").strip()
    if window and window.lower() not in ("all", "all day"):
        bits.append(window.split("(")[0].strip())
    if deal.get("valid_until"):
        bits.append(f"until {str(deal['valid_until'])[:10]}")
    return " · ".join(bits) or None


def _num(value):
    value = float(value)
    return int(value) if value == int(value) else round(value, 2)


def list_for_branch(db, catalog, branch: dict | None, now: datetime, include_drafts: bool = False) -> list:
    out = []
    for d in catalog.deals():
        if not include_drafts and (d.get("approval_status") or DRAFT) == DRAFT:
            continue
        out.append(view(catalog, d, branch, now))
    out.sort(key=lambda v: (not v["can_order"], v["price_pkr"]))
    return out


# ------------------------------------------------------------------ the staff's deal editor
def _window(start, end) -> str:
    if not start and not end:
        return "All"
    m = WINDOW_RE.match(f"{start}-{end}")
    if not m:
        raise DealError("Times must look like 12:00 and 16:00 (24-hour clock), or leave both empty for all day.")
    return f"{int(m[1]):02d}:{m[2]}-{int(m[3]):02d}:{m[4]}"


def _item(catalog, menu_id, qty, variant_id=None) -> dict:
    item = catalog.get(str(menu_id or "").strip().upper()) or catalog.best_by_name(str(menu_id or ""))
    if item is None:
        raise DealError(f"Dish '{menu_id}' was not found on the menu.")
    try:
        q = int(qty)
    except (TypeError, ValueError):
        raise DealError(f"{item['item_name']}: quantity must be a whole number.")
    if not 1 <= q <= 20:
        raise DealError(f"{item['item_name']}: quantity must be 1 to 20.")
    if variant_id:
        v = next((v for v in item.get("variants", []) if v["variant_id"] == variant_id), None)
        if v is None:
            raise DealError(f"{item['item_name']} has no size '{variant_id}'.")
    else:
        approved = [v for v in item.get("variants", []) if v.get("approved_for_orders") == "Yes"] or item.get("variants", [])
        v = approved[0] if approved else {}
    return {"menu_id": item["menu_id"], "variant_id": v.get("variant_id"), "item_name": item["item_name"], "qty": q}


def save_deal(db, catalog, *, name, price_pkr, items: list, choice_groups_in: list | None = None, deal_id: str | None = None,
              description=None, branches="Both", days=None, start_time=None, end_time=None, valid_until=None,
              status: str = DRAFT, by: str = "staff", now_fn=now_pkt) -> dict:
    """Create a deal (deal_id None) or change one. items = [{"menu_id", "qty", "variant_id"?}];
    choice_groups_in = [{"label": "Drink", "qty": 1, "options": ["MENU032", "MENU029"]}]."""
    title = clean(name, 60)
    if len(title) < 3:
        raise DealError("Give the deal a name (3 to 60 characters).")
    try:
        price = float(str(price_pkr).replace(",", ""))
    except (TypeError, ValueError):
        raise DealError("The deal price must be a number.")
    if not 1 <= price <= 100_000:
        raise DealError("The deal price must be between 1 and 100,000.")
    fixed = [_item(catalog, i.get("menu_id"), i.get("qty", 1), i.get("variant_id")) for i in items or [] if i.get("menu_id")]
    groups = []
    for g in choice_groups_in or []:
        options = [_item(catalog, m, 1) for m in g.get("options") or [] if m]
        if not options:
            continue
        label = clean(g.get("label"), 30) or "Choice"
        try:
            qty = int(g.get("qty") or 1)
        except (TypeError, ValueError):
            raise DealError(f"{label}: quantity must be a whole number.")
        groups.append({"label": label, "qty": max(1, min(qty, 20)),
                       "options": [{k: o[k] for k in ("menu_id", "variant_id", "item_name")} for o in options]})
    if len(fixed) + len(groups) < 2 and sum(i["qty"] for i in fixed) + sum(g["qty"] for g in groups) < 2:
        raise DealError("A deal needs at least two things in it.")
    if status not in STATUSES:
        raise DealError(f"Status must be one of: {', '.join(STATUSES)}.")
    wanted_days = [d for d in days or [] if d in DAYS]
    until = None
    if valid_until:
        try:
            until = date.fromisoformat(str(valid_until)[:10]).isoformat()
        except ValueError:
            raise DealError("The end date must look like 2027-01-31.")
    old = get(db, deal_id) if deal_id else None
    if deal_id and old is None:
        raise DealError(f"Deal {deal_id} was not found.", 404)
    did = old["_id"] if old else _next_id(db)
    now = iso(now_fn())
    doc = {**(old or {}), "_id": did, "deal_id": did, "deal_name": title, "deal_type": (old or {}).get("deal_type") or "Combo",
           "description": clean(description, 200) or None, "deal_price_pkr": _num(price), "currency": "PKR",
           "approval_status": status, "branches": clean(branches, 120) or "Both", "service_window": _window(start_time, end_time),
           "items": fixed, "choice_groups": groups, "days": wanted_days, "valid_until": until,
           "updated_at": now, "updated_by": clean(by, 60) or "staff", "created_at": (old or {}).get("created_at") or now}
    doc.setdefault("stack_bank_discount", "No")
    db[DEALS].replace_one({"_id": did}, doc, upsert=True)
    catalog.invalidate()
    activity.log(db, "deal.changed" if old else "deal.added", by=clean(by, 60) or "staff", ref=did, now=now_fn(),
                 detail=f"{title}: PKR {doc['deal_price_pkr']:,}, {status}")
    return doc


def _next_id(db) -> str:
    numbers = [int(m[1]) for d in db[DEALS].find({}, {"_id": 1}) if (m := re.match(r"DEAL(\d+)$", d["_id"]))]
    return f"DEAL{(max(numbers) + 1 if numbers else 1):03d}"


def set_status(db, catalog, deal_id: str, status: str, *, by: str = "staff", now_fn=now_pkt) -> dict:
    deal = get(db, deal_id)
    if deal is None:
        raise DealError(f"Deal {deal_id} was not found.", 404)
    if status not in STATUSES:
        raise DealError(f"Status must be one of: {', '.join(STATUSES)}.")
    db[DEALS].update_one({"_id": deal["_id"]}, {"$set": {"approval_status": status, "updated_at": iso(now_fn()),
                                                        "updated_by": clean(by, 60) or "staff"}})
    catalog.invalidate()
    activity.log(db, "deal.status", by=clean(by, 60) or "staff", ref=deal["_id"], now=now_fn(),
                 detail=f"{deal['deal_name']}: {deal.get('approval_status')} -> {status}")
    return get(db, deal["_id"])


def delete_deal(db, catalog, deal_id: str, *, by: str = "staff", now_fn=now_pkt) -> None:
    deal = get(db, deal_id)
    if deal is None:
        raise DealError(f"Deal {deal_id} was not found.", 404)
    if db["orders"].find_one({"lines.deal_id": deal["_id"]}, {"_id": 1}):
        raise DealError("This deal has been ordered before, so it is kept for the records. Pause it instead.", 409)
    db[DEALS].delete_one({"_id": deal["_id"]})
    catalog.invalidate()
    activity.log(db, "deal.deleted", by=clean(by, 60) or "staff", ref=deal["_id"], now=now_fn(),
                 detail=f"{deal['deal_name']} deleted")


def sales(db, deal_id: str, since: str) -> dict:
    """How many of this deal were sold since a date (cancelled / rejected orders do not count)."""
    qty, revenue = 0, 0.0
    for o in db["orders"].find({"lines.deal_id": deal_id, "business_date": {"$gte": since},
                                "status": {"$nin": ["CANCELLED", "REJECTED"]}}, {"lines": 1}):
        for ln in o["lines"]:
            if ln.get("deal_id") == deal_id:
                qty += int(ln["qty"])
                revenue += float(ln.get("line_total_pkr") or 0)
    return {"qty": qty, "revenue_pkr": _num(revenue)}
