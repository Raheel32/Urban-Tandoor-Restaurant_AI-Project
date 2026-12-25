"""'Goes well with' (Phase 10, docs/PAIRINGS.md): which dishes customers order TOGETHER, per branch, from real orders.

How it is counted
  * every order of the last PAIRINGS_DAYS days at that branch (cancelled and rejected orders do not count)
  * the dishes of one order, each counted once (2 x biryani is still "biryani"); the dishes inside a deal count too
  * for each pair of dishes: in how many orders they appeared together

How it is used
  The upsell after something is added (chatbot/suggest.py) still follows its own rules: one drink, then one dessert, in
  stock, at least UPSELL_MIN_PKR. Among those, the dish that goes best with what is ALREADY IN THE CART wins:
      share = orders with (cart dish + candidate) / orders with the cart dish
  A pair must have been ordered together at least PAIRINGS_MIN_TOGETHER times and the share must be at least
  PAIRINGS_MIN_SHARE, so one odd order never decides. When the branch has fewer than PAIRINGS_MIN_ORDERS orders in the
  period, there is not enough data yet and the branch's best seller is suggested as before.

The counts are saved per branch in the `pairings` collection and counted again when they are older than
PAIRINGS_REFRESH_HOURS (24 h: in practice once a day, on the first suggestion of the day), or when a manager presses
"Count again" on the staff Pairings screen."""
from collections import Counter
from datetime import datetime, timedelta
from itertools import combinations

from chatbot.clock import now_pkt
from . import config
from .common import iso
from .orders import ORDERS

PAIRINGS = "pairings"
KEEP_PAIRS = 400                                      # the strongest pairs kept per branch (plenty for one menu)


def _dishes(order: dict) -> set:
    found = set()
    for ln in order.get("lines") or []:
        if ln.get("deal_id"):                           # a deal: the dishes inside it
            found.update(p["menu_id"] for p in ln.get("parts") or [] if p.get("menu_id"))
        elif ln.get("menu_id"):
            found.add(ln["menu_id"])
    return found


def count(db, branch_id: str, *, now_fn=now_pkt) -> dict:
    """Count the pairs at one branch now and save them. Returns the saved document."""
    now = now_fn()
    since = (now - timedelta(days=config.PAIRINGS_DAYS)).date().isoformat()
    query = {"branch_id": branch_id, "business_date": {"$gte": since}, "status": {"$nin": ["CANCELLED", "REJECTED"]}}
    items: Counter = Counter()
    pairs: Counter = Counter()
    orders = 0
    for order in db[ORDERS].find(query, {"lines.menu_id": 1, "lines.deal_id": 1, "lines.parts.menu_id": 1}).limit(20000):
        dishes = _dishes(order)
        if not dishes:
            continue
        orders += 1
        items.update(dishes)
        pairs.update(combinations(sorted(dishes), 2))
    doc = {"_id": branch_id, "computed_at": iso(now), "days": config.PAIRINGS_DAYS, "since": since, "orders": orders,
           "items": [{"menu_id": m, "n": n} for m, n in items.most_common()],
           "pairs": [{"a": a, "b": b, "n": n} for (a, b), n in pairs.most_common(KEEP_PAIRS)
                     if n >= config.PAIRINGS_MIN_TOGETHER]}
    db[PAIRINGS].replace_one({"_id": branch_id}, doc, upsert=True)
    return doc


def get(db, branch_id: str, *, now_fn=now_pkt, refresh: bool = True) -> dict | None:
    """The saved counts, counted again first when they are older than PAIRINGS_REFRESH_HOURS."""
    doc = db[PAIRINGS].find_one({"_id": branch_id})
    if refresh and (doc is None or datetime.fromisoformat(doc["computed_at"])
                    <= now_fn() - timedelta(hours=config.PAIRINGS_REFRESH_HOURS)):
        doc = count(db, branch_id, now_fn=now_fn)
    return doc


def enough_data(doc: dict | None) -> bool:
    return bool(doc) and doc["orders"] >= config.PAIRINGS_MIN_ORDERS


def partners(doc: dict | None, cart_ids, candidates=None) -> dict:
    """{candidate menu_id: {"share", "together", "with"}} for dishes that go with something in the cart.
    `with` is the cart dish it goes best with. Empty when there is not enough data."""
    if not enough_data(doc):
        return {}
    cart_ids = set(cart_ids)
    item_n = {i["menu_id"]: i["n"] for i in doc["items"]}
    allowed = set(candidates) if candidates is not None else None
    best: dict = {}
    for p in doc["pairs"]:
        for have, other in ((p["a"], p["b"]), (p["b"], p["a"])):
            if have not in cart_ids or other in cart_ids or (allowed is not None and other not in allowed):
                continue
            share = p["n"] / max(1, item_n.get(have, 0))
            if share < config.PAIRINGS_MIN_SHARE:
                continue
            if other not in best or (share, p["n"]) > (best[other]["share"], best[other]["together"]):
                best[other] = {"share": round(share, 3), "together": p["n"], "with": have}
    return best


def report(doc: dict | None, catalog, limit: int = 50, ids: bool = False) -> list:
    """The staff Pairings table: the strongest pairs, both ways round ('of orders with A, x % also had B')."""
    if not doc:
        return []
    item_n = {i["menu_id"]: i["n"] for i in doc["items"]}

    def name(m):
        return (catalog.get(m) or {}).get("item_name") or m
    rows = []
    for p in doc["pairs"]:
        a, b = sorted((p["a"], p["b"]), key=lambda m: -item_n.get(m, 0))      # the more popular dish first
        rows.append({"dish": name(a), "goes_with": name(b), **({"ids": [a, b]} if ids else {}), "orders_together": p["n"],
                     "share_pct": round(100 * p["n"] / max(1, item_n.get(a, 0))),
                     "reverse_pct": round(100 * p["n"] / max(1, item_n.get(b, 0)))})
    rows.sort(key=lambda r: (-r["orders_together"], -r["share_pct"]))
    return rows[:limit]
