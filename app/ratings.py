"""
RATINGS - "How was your food?" after a completed order. See docs/RATINGS.md.

    order COMPLETED ──30 min──► the app shows a card / WhatsApp sends a list ──► food ⭐1-5, service ⭐1-5
                                                                                 + optional: each dish ⭐, a comment
    any 1 or 2 stars ──► a complaint is opened by itself (app/complaints.py), so staff are alerted and can answer

* One rating per order (_id = the order number). It can be changed or completed for RATING_DAYS after the order: WhatsApp
  sends it in small steps (food, then service, then dishes), the app all at once.
* Only a COMPLETED order of the customer's own can be rated (checked by chatbot/webchat.py and chatbot/whatsapp_bot.py).
* Comments are for staff only. The website and the app show a dish's average once it has RATING_PUBLIC_MIN ratings, unless
  staff switch that off (Ratings screen; app/menu_settings.py).

    ratings   {_id: order_no, branch_id, food, service, dishes: [{menu_id, name, stars}], comment, low, complaint_no,
               customer: {name, phone}, source: app|whatsapp, created_at, updated_at}
"""
import logging
from datetime import datetime, timedelta

from chatbot.clock import now_pkt
from . import activity, complaints, config, menu_settings
from .common import clean, iso

log = logging.getLogger(__name__)

RATINGS = "ratings"
COMMENT_MAX = 300
PUBLIC_DAYS = 180                    # the stars customers see are about the last half year, not about years ago


class RatingError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ which orders, which dishes
def completed_at(order: dict) -> datetime | None:
    text = order.get("completed_at") or next((h.get("at") for h in reversed(order.get("status_history") or [])
                                              if h.get("status") == "COMPLETED"), None)
    try:
        return datetime.fromisoformat(text) if text else None
    except (TypeError, ValueError):
        return None


def rateable(order: dict) -> list:
    """The dishes of an order, each once: [{menu_id, name}]. A deal counts as the dishes inside it."""
    found: dict = {}
    for line in order.get("lines") or []:
        for d in (line.get("parts") or []) if line.get("deal_id") else [line]:
            if d.get("menu_id"):
                found.setdefault(d["menu_id"], d.get("item_name") or d["menu_id"])
    return [{"menu_id": k, "name": v} for k, v in found.items()]


def can_rate(order: dict, now: datetime) -> bool:
    done = completed_at(order)
    return (config.RATINGS_ENABLED and order.get("status") == "COMPLETED" and done is not None
            and now - done <= timedelta(days=config.RATING_DAYS))


def get(db, order_no: str) -> dict | None:
    return db[RATINGS].find_one({"_id": order_no})


def waiting(db, order_nos, now_fn=now_pkt) -> dict | None:
    """The newest of these orders that finished RATING_ASK_MINUTES ago and has no rating yet: the app asks about it."""
    if not config.RATINGS_ENABLED or not order_nos:
        return None
    now = now_fn()
    found = list(db["orders"].find({"_id": {"$in": list(order_nos)}, "status": "COMPLETED", "completed_at": {
        "$gte": iso(now - timedelta(days=config.RATING_DAYS)),
        "$lte": iso(now - timedelta(minutes=config.RATING_ASK_MINUTES))}}).sort("completed_at", -1).limit(10))
    rated = {r["_id"] for r in db[RATINGS].find({"_id": {"$in": [o["_id"] for o in found]}}, {"_id": 1})}
    return next((o for o in found if o["_id"] not in rated), None)


# ------------------------------------------------------------------ the customer rates
def _stars(value, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5:
        raise RatingError(f"Please give {what} 1 to 5 stars.")
    return value


def save(db, *, order: dict, food=None, service=None, dishes: dict | None = None, comment=None, source: str = "app",
         now_fn=now_pkt) -> dict:
    """Save (or add to) the rating of an order that is already checked as the customer's own. `dishes`: {menu_id: stars}."""
    now = now_fn()
    if not can_rate(order, now):
        raise RatingError("Only a completed order can be rated, up to "
                          f"{config.RATING_DAYS} days after it.", 409)
    no = order["order_no"]
    old = get(db, no)
    if old is None and food is None:
        raise RatingError("Please rate the food first.")
    changes: dict = {"updated_at": iso(now)}
    if food is not None:
        changes["food"] = _stars(food, "the food")
    if service is not None:
        changes["service"] = _stars(service, "the service")
    if dishes:
        names = {d["menu_id"]: d["name"] for d in rateable(order)}
        stars = {d["menu_id"]: d["stars"] for d in (old or {}).get("dishes") or []}
        for menu_id, value in dishes.items():
            if menu_id not in names:
                raise RatingError("That dish was not in this order.")
            stars[menu_id] = _stars(value, names[menu_id])
        changes["dishes"] = [{"menu_id": k, "name": names.get(k, k), "stars": v} for k, v in stars.items()]
    if comment is not None and clean(comment, COMMENT_MAX):
        changes["comment"] = clean(comment, COMMENT_MAX)
    merged = {**(old or {}), **changes}
    changes["low"] = any(s <= config.RATING_LOW_STARS for s in [merged.get("food") or 5, merged.get("service") or 5,
                                                                *(d["stars"] for d in merged.get("dishes") or [])])
    customer = order.get("customer") or {}
    db[RATINGS].update_one({"_id": no}, {"$set": changes, "$setOnInsert": {
        "branch_id": order["branch_id"], "source": source, "created_at": iso(now), "complaint_no": None,
        "customer": {"name": customer.get("name"), "phone": customer.get("phone")}}}, upsert=True)
    if old is None:
        activity.log(db, "rating.received", by="customer", branch_id=order["branch_id"], ref=no, now=now,
                     detail=summary(merged))
    if changes["low"]:
        try:
            _complaint(db, order, get(db, no), source, now_fn)
        except Exception:                                  # the stars are saved; a complaint problem must not lose them
            log.exception("low rating of %s: the complaint could not be saved", no)
    return get(db, no)


def summary(r: dict) -> str:
    """'Food 2/5 · Service 4/5 · Garlic Naan 1/5' - only the dishes with few stars are named."""
    parts = [f"Food {r['food']}/5"] if r.get("food") else []
    if r.get("service"):
        parts.append(f"Service {r['service']}/5")
    parts += [f"{d['name']} {d['stars']}/5" for d in r.get("dishes") or [] if d["stars"] <= config.RATING_LOW_STARS]
    return " · ".join(parts)


def _complaint(db, order: dict, r: dict, source: str, now_fn) -> None:
    """A low rating becomes ONE complaint. When the customer adds more (service, a comment), its text is updated."""
    words = summary(r) + (f' - "{r["comment"]}"' if r.get("comment") else "")
    if r.get("complaint_no"):
        db[complaints.COMPLAINTS].update_one(
            {"_id": r["complaint_no"], "from_rating": True, "status": {"$ne": complaints.RESOLVED}},
            {"$set": {"text": words, "updated_at": iso(now_fn())}})
        return
    already = db[complaints.COMPLAINTS].find_one({"order_no": r["_id"], "status": {"$ne": complaints.RESOLVED}})
    if already:                                            # they reported a problem before: staff see the stars there
        db[complaints.COMPLAINTS].update_one({"_id": already["_id"]}, {"$push": {"notes": {
            "at": iso(now_fn()), "by": "Rating", "text": words}}})
        number = already["_id"]
    else:
        bad_food = r["food"] <= config.RATING_LOW_STARS or any(d["stars"] <= config.RATING_LOW_STARS
                                                               for d in r.get("dishes") or [])
        made = complaints.create(db, order={**order, "created_at": iso(completed_at(order))}, text=words,
                                 kind="quality" if bad_food else "other", source=source, now_fn=now_fn)
        number = made["complaint_no"]
        db[complaints.COMPLAINTS].update_one({"_id": number}, {"$set": {"from_rating": True}})
    db[RATINGS].update_one({"_id": r["_id"]}, {"$set": {"complaint_no": number}})


def customer_view(db, order: dict, now_fn=now_pkt) -> dict | None:
    """What the tracking screen needs: can it be rated, the dishes, and the stars given so far. None = not finished yet."""
    if order.get("status") != "COMPLETED":
        return None
    r = get(db, order["order_no"]) or {}
    open_ = can_rate(order, now_fn())
    if not open_ and not r:
        return None
    return {"can_rate": open_, "rated": bool(r), "food": r.get("food"), "service": r.get("service"), "low": bool(r.get("low")),
            "comment": r.get("comment"), "dishes": {d["menu_id"]: d["stars"] for d in r.get("dishes") or []},
            "rateable": rateable(order), "low_stars": config.RATING_LOW_STARS}


# ------------------------------------------------------------------ the numbers for staff
def _average(values: list) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _numbers(rows: list) -> dict:
    return {"ratings": len(rows), "food": _average([r["food"] for r in rows if r.get("food")]),
            "service": _average([r["service"] for r in rows if r.get("service")]), "low": sum(bool(r.get("low")) for r in rows)}


def stats(db, *, branch_ids: list, days: int = 30, now_fn=now_pkt) -> dict:
    """{"total", "branches": [...], "dishes": [... lowest average first], "recent": [... newest first]} of these branches."""
    since = iso(now_fn() - timedelta(days=days))
    rows = list(db[RATINGS].find({"branch_id": {"$in": list(branch_ids)}, "created_at": {"$gte": since}})
                .sort("created_at", -1))
    dishes: dict = {}
    for r in rows:
        for d in r.get("dishes") or []:
            dishes.setdefault(d["menu_id"], {"menu_id": d["menu_id"], "name": d["name"], "stars": []})["stars"].append(d["stars"])
    table = [{"menu_id": d["menu_id"], "name": d["name"], "ratings": len(d["stars"]), "average": _average(d["stars"]),
              "low": sum(s <= config.RATING_LOW_STARS for s in d["stars"])} for d in dishes.values()]
    return {"total": _numbers(rows), "recent": rows,
            "branches": [{"branch_id": b, **_numbers([r for r in rows if r["branch_id"] == b])} for b in branch_ids],
            "dishes": sorted(table, key=lambda d: (d["average"], -d["ratings"], d["name"]))}


# ------------------------------------------------------------------ the stars customers see
def public_stars(db, now_fn=now_pkt) -> dict:
    """{menu_id: {"average", "count"}} for dishes with at least RATING_PUBLIC_MIN ratings. {} when staff hide them."""
    if not config.RATINGS_ENABLED or not menu_settings.show_ratings(db):
        return {}
    since = iso(now_fn() - timedelta(days=PUBLIC_DAYS))
    found = db[RATINGS].aggregate([{"$match": {"created_at": {"$gte": since}}}, {"$unwind": "$dishes"},
                                   {"$group": {"_id": "$dishes.menu_id", "average": {"$avg": "$dishes.stars"},
                                               "count": {"$sum": 1}}}])
    return {d["_id"]: {"average": round(d["average"], 1), "count": d["count"]} for d in found
            if d["count"] >= max(1, config.RATING_PUBLIC_MIN)}
