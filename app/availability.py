"""
Live availability rules, shared by the API (/availability) and the chatbot (cart checks).

One place for the rule "how many portions can the kitchen make right now?" means the API and the
chatbot can never disagree. Exact decimal arithmetic avoids float surprises (3.0 / 0.1 -> 29.999...).
"""
from collections import defaultdict
from decimal import Decimal


def _dec(value) -> Decimal:
    return Decimal(str(value if value is not None else 0))


def max_portions(recipe: list, available: dict) -> int | None:
    """Portions makeable from current stock = the scarcest ingredient. None if the dish has no recipe."""
    if not recipe:
        return None
    best = None
    for line in recipe:
        qty = _dec(line["qty_per_portion"])
        portions = 0 if qty == 0 else int(_dec(available.get(line["ingredient_id"])) // qty)
        best = portions if best is None else min(best, portions)
    return best


def status_for(enabled_for_order: str | None, live: int | None) -> str:
    if enabled_for_order == "Paused":                      # staff switched the dish off for now (app/menu_admin.py)
        return "PAUSED"
    if enabled_for_order != "Yes":
        return "DISABLED"
    if live is None:
        return "NO_RECIPE"
    if live <= 0:
        return "OUT_OF_STOCK"
    if live < 10:
        return "LOW"
    return "AVAILABLE"


def branch_stock(db, branch_id: str) -> dict:
    """{ingredient_id: available quantity} for one branch."""
    return {s["ingredient_id"]: s.get("available") for s in db["branch_stock"].find({"branch_id": branch_id})}


def ingredient_needs(item: dict, qty: int = 1, multiplier=1, addons=()) -> dict:
    """Ingredients (as Decimal) needed to make `qty` of a dish, including add-on ingredients."""
    need: dict = defaultdict(Decimal)
    for line in item.get("recipe", []):
        need[line["ingredient_id"]] += _dec(line["qty_per_portion"]) * _dec(multiplier) * qty
    for addon in addons:
        if addon.get("ingredient_id") and addon.get("qty_ingredient_units"):
            need[addon["ingredient_id"]] += _dec(addon["qty_ingredient_units"]) * qty
    return dict(need)


def branch_availability(db, branch_id: str, menu_id: str | None = None) -> list:
    available = branch_stock(db, branch_id)
    query: dict = {"branches.branch_id": branch_id, "catalog_status": {"$ne": "Hidden"}}
    if menu_id:
        query["_id"] = menu_id
    out = []
    for item in db["menu_items"].find(query).sort("_id"):
        offer = next(b for b in item["branches"] if b["branch_id"] == branch_id)
        live = max_portions(item.get("recipe", []), available)
        out.append({"menu_id": item["menu_id"], "item_name": item["item_name"], "price_pkr": offer.get("price_pkr"),
                    "enabled_for_order": offer.get("enabled_for_order"),
                    "snapshot_max_portions": offer.get("snapshot_max_portions"),
                    "live_max_portions": live, "availability": status_for(offer.get("enabled_for_order"), live)})
    return out
