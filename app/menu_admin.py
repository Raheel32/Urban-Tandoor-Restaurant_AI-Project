"""
DISHES ON SALE and BRANCH DETAILS, changed by staff (dashboard -> Menu, Branches; docs/MENU.md).

    set_price    the price of the normal size, at one branch or at several
    set_size     another size (Half, Large ...): its price, and whether it can be ordered (the same at every branch)
    set_on_sale  switch a dish on or off at a branch. Off = "Paused": customers read "Not available right now"
    set_address  the address customers see
    reapply      after `python -m app.ingest`

How a price is found (chatbot/cart.py): a size that costs the dish's base price is the NORMAL size and costs what the branch
says; every other size has its own price. So the base price and the normal size always change together, and no other size may
get exactly the base price.

Your data files (JSON) know nothing about these changes, and `python -m app.ingest` writes the files into the database again.
So every change is also written down in `staff_changes`, and reapply() puts the changes back at the end of an import.

Orders that were already placed keep the price they were placed with.
"""
from pymongo.errors import DuplicateKeyError

from chatbot.clock import now_pkt

from . import activity, config, menu_settings
from .common import clean, iso
from .money import money, out

CHANGES = "staff_changes"
PAUSED, YES = "Paused", "Yes"            # enabled_for_order of a branch. Only "Yes" can be ordered.
MAX_PRICE = 200_000
_KEY = {"branches": "branch_id", "variants": "variant_id"}


class MenuAdminError(Exception):
    def __init__(self, text: str, status: int = 409):
        super().__init__(text)
        self.status = status


# ---------------------------------------------------------------- reading
def _dish(db, menu_id) -> dict:
    item = db["menu_items"].find_one({"_id": str(menu_id or "")})
    if item is None:
        raise MenuAdminError("This dish was not found.", 404)
    return item


def _offer(item: dict, branch_id: str) -> dict:
    offer = next((b for b in item.get("branches") or [] if b["branch_id"] == branch_id), None)
    if offer is None:
        raise MenuAdminError(f"{item['item_name']} is not on the menu of this branch.")
    return offer


def is_normal(item: dict, variant: dict) -> bool:
    return variant.get("price_pkr") == item.get("base_price_pkr")


def veg_mark(item: dict) -> str:
    """"yes" / "no" / "" (nobody checked it). The data file only guesses, and a guess never gets the green mark."""
    hint = str(item.get("dietary_hint") or "").lower()
    if "candidate" in hint or "verify" in hint:
        return ""
    return "yes" if hint.startswith("veg") else "no" if hint.startswith("non") else ""


def view(item: dict, branch_id: str) -> dict | None:
    """One row of the Menu screen."""
    offer = next((b for b in item.get("branches") or [] if b["branch_id"] == branch_id), None)
    if offer is None:
        return None
    price = offer.get("price_pkr") if offer.get("price_pkr") is not None else item.get("base_price_pkr")
    return {"id": item["_id"], "name": item["item_name"], "category": item.get("category") or "Other", "price": price,
            "on": offer.get("enabled_for_order") == YES, "paused": offer.get("enabled_for_order") == PAUSED,
            "draft": menu_settings.is_coming_soon(item), "status": item.get("catalog_status") or "Active",
            "recipe": bool(item.get("recipe")), "hidden": menu_settings.is_hidden(item), "mine": bool(item.get("added_in_app")),
            "description": item.get("description") or "", "category_id": item.get("category_id"), "minutes": item.get("prep_time_min"),
            "parts": [{"id": r["ingredient_id"], "qty": r["qty_per_portion"]} for r in item.get("recipe") or []], "special": bool(item.get("chef_special")), "veg": veg_mark(item),
            "prices": {b["branch_id"]: b.get("price_pkr") for b in item.get("branches") or []},
            "sizes": [{"id": v["variant_id"], "name": v.get("variant_name") or v["variant_id"], "normal": is_normal(item, v),
                       "price": price if is_normal(item, v) else v.get("price_pkr"), "on": v.get("approved_for_orders") == YES}
                      for v in item.get("variants") or []]}


def list_dishes(db, branch_id: str) -> list:
    rows = [view(i, branch_id) for i in db["menu_items"].find({"branches.branch_id": branch_id})]
    return sorted((r for r in rows if r), key=lambda r: (r["category"], r["name"]))


# ---------------------------------------------------------------- writing
def _merge(doc: dict, fields: dict) -> dict:
    """The document with `fields` put in. "branches" and "variants" are {id: {field: value}}; ids that are gone are skipped."""
    new = dict(doc)
    for key, value in fields.items():
        if key in _KEY and isinstance(value, dict):
            new[key] = [{**row, **value.get(row[_KEY[key]], {})} for row in doc.get(key) or []]
        else:
            new[key] = value
    return new


def _save(db, collection: str, doc: dict, fields: dict, by: str, now) -> dict:
    """Write the change, but only if nobody changed the same document since we read it. Then note it for reapply()."""
    new = _merge(doc, fields)
    changed = {k: new[k] for k in fields}
    result = db[collection].update_one({"_id": doc["_id"], **{k: doc.get(k) for k in fields}},
                                       {"$set": {**changed, "updated_at": iso(now)}})
    if result.matched_count != 1:
        raise MenuAdminError("Somebody just changed the same thing. Look at it again, then retry.")
    note = {f"fields.{k}.{i}.{f}": v for k, rows in fields.items() if k in _KEY for i, row in rows.items() for f, v in row.items()}
    note.update({f"fields.{k}": v for k, v in fields.items() if k not in _KEY})
    db[CHANGES].update_one({"_id": f"{collection}:{doc['_id']}"},
                           {"$set": {**note, "collection": collection, "doc_id": doc["_id"], "by": by, "at": iso(now)}}, upsert=True)
    return new


def reapply(db) -> int:
    """After an import: put the prices, switches and addresses staff changed back. Returns how many documents."""
    n = 0
    for change in db[CHANGES].find({}):
        doc = db[change["collection"]].find_one({"_id": change["doc_id"]})
        if doc is None:
            continue
        new = _merge(doc, change["fields"])
        if new != doc:
            db[change["collection"]].update_one({"_id": doc["_id"]}, {"$set": {k: new[k] for k in change["fields"]}})
            n += 1
    return n


def _price(value) -> int | float:
    try:
        amount = money(value)
    except ValueError as exc:
        raise MenuAdminError(str(exc), 422)
    if not 0 < amount <= MAX_PRICE:
        raise MenuAdminError(f"A price is more than 0 and at most PKR {MAX_PRICE:,}.", 422)
    return out(amount)


def _one_price_per_size(item: dict) -> None:
    """Two sizes with the base price would both follow the branch price (see the top of this file)."""
    same = [v.get("variant_name") for v in item.get("variants") or [] if is_normal(item, v)]
    if len(same) > 1:
        raise MenuAdminError(f"{' and '.join(str(s) for s in same)} would cost the same. Give every size its own price.", 422)


def set_price(db, menu_id: str, branch_ids: list, price, *, by: str = "staff", now_fn=now_pkt) -> dict:
    item, price = _dish(db, menu_id), _price(price)
    for b in branch_ids:
        _offer(item, b)
    fields: dict = {"branches": {b: {"price_pkr": price} for b in branch_ids}}
    if not {b["branch_id"] for b in item["branches"]} - set(branch_ids):           # every branch: the general price too
        fields["base_price_pkr"] = price
        normal = [v["variant_id"] for v in item.get("variants") or [] if is_normal(item, v)]
        if normal:
            fields["variants"] = {v: {"price_pkr": price} for v in normal}
    _one_price_per_size(_merge(item, fields))
    old = {b["branch_id"]: b.get("price_pkr") for b in item["branches"]}
    new = _save(db, "menu_items", item, fields, by, now_fn())
    for b in branch_ids:
        activity.log(db, "menu.price", by=by, branch_id=b, ref=item["_id"], now=now_fn(),
                     detail=f"{item['item_name']}: PKR {out(old.get(b) or 0):,} -> {price:,}")
    return new


def set_size(db, menu_id: str, variant_id: str, *, price=None, on: bool | None = None, by: str = "staff", now_fn=now_pkt) -> dict:
    item = _dish(db, menu_id)
    size = next((v for v in item.get("variants") or [] if v["variant_id"] == variant_id), None)
    if size is None:
        raise MenuAdminError("This size was not found.", 404)
    change: dict = {}
    if price is not None:
        if is_normal(item, size):
            raise MenuAdminError("This is the normal size: change the dish's price instead.")
        change["price_pkr"] = _price(price)
    if on is not None:
        change["approved_for_orders"] = YES if on else "No"
    if not change:
        return item
    new = _merge(item, {"variants": {variant_id: change}})
    _one_price_per_size(new)
    if not any(v.get("approved_for_orders") == YES for v in new["variants"]) and not menu_settings.is_coming_soon(item):
        raise MenuAdminError("At least one size must stay on. To stop selling the dish, switch the whole dish off.")
    new = _save(db, "menu_items", item, {"variants": {variant_id: change}}, by, now_fn())
    activity.log(db, "menu.size", by=by, ref=item["_id"], now=now_fn(),
                 detail=f"{item['item_name']}, {size.get('variant_name')}: "
                        + ", ".join((f"PKR {v:,}" if k == "price_pkr" else "on" if v == YES else "off") for k, v in change.items()))
    return new


def set_on_sale(db, menu_id: str, branch_ids: list, on: bool, *, without_recipe: bool = False, by: str = "staff",
                now_fn=now_pkt) -> dict:
    """On: customers can order it here. A dish that is still "Coming soon" is made ready for sale at the same time.
    Without a recipe the stock does not go down when it is sold, so staff must say that this is fine."""
    item = _dish(db, menu_id)
    for b in branch_ids:
        _offer(item, b)
    fields: dict = {"branches": {b: {"enabled_for_order": YES if on else PAUSED} for b in branch_ids}}
    if on:
        if item.get("base_price_pkr") is None:
            raise MenuAdminError("Give the dish a price first.")
        if not item.get("recipe") and not without_recipe:
            raise MenuAdminError(f"{item['item_name']} has no recipe yet: the stock will not go down when it is sold, and it never "
                                 "shows as sold out. Tick the box if you want to sell it anyway.")
        for b in branch_ids:
            fields["branches"][b]["base_variant_orderable"] = YES
        if menu_settings.is_coming_soon(item):
            fields["catalog_status"] = "Active"
        if not any(v.get("approved_for_orders") == YES for v in item.get("variants") or []):
            normal = next((v for v in item.get("variants") or [] if is_normal(item, v)), None)
            if normal is None:
                raise MenuAdminError("This dish has no size with a price. Correct it in the data first.")
            fields["variants"] = {normal["variant_id"]: {"approved_for_orders": YES}}
    elif menu_settings.is_coming_soon(item):
        raise MenuAdminError("This dish is not on sale yet.")
    new = _save(db, "menu_items", item, fields, by, now_fn())
    for b in branch_ids:
        activity.log(db, "menu.on" if on else "menu.off", by=by, branch_id=b, ref=item["_id"], now=now_fn(),
                     detail=f"{item['item_name']}: " + ("on sale" if on else "switched off"))
    return new


VEG = {"yes": "Vegetarian", "no": "Non-vegetarian", "": "Not checked"}


def set_marks(db, menu_id: str, *, special: bool | None = None, veg: str | None = None, by: str = "staff", now_fn=now_pkt) -> dict:
    """The labels customers see: Chef's Special, and the green Veg mark. They count at every branch."""
    item, fields, said = _dish(db, menu_id), {}, []
    if special is not None:
        fields["chef_special"] = bool(special)
        said.append("Chef's Special " + ("on" if special else "off"))
    if veg is not None:
        if veg not in VEG:
            raise MenuAdminError("Choose yes, no or not checked.", 422)
        fields["dietary_hint"] = VEG[veg]
        said.append(VEG[veg])
    if not fields:
        return item
    new = _save(db, "menu_items", item, fields, by, now_fn())
    activity.log(db, "menu.marks", by=by, ref=item["_id"], now=now_fn(), detail=f"{item['item_name']}: {', '.join(said)}")
    return new


# ---------------------------------------------------------------- a new dish
FIRST_OWN = 5001                    # own dishes are MENU5001, MENU5002 ...: the data files can grow without a clash


def _recipe(db, rows) -> list:
    found, seen = [], set()
    for r in rows or []:
        if not r.get("id"):
            continue
        part = db["ingredients"].find_one({"_id": str(r["id"])})
        if part is None or part["_id"] in seen:
            raise MenuAdminError("Choose every ingredient once, from the list.", 422)
        seen.add(part["_id"])
        try:
            qty = float(r.get("qty") or 0)
        except (TypeError, ValueError):
            qty = 0
        if not 0 < qty <= 1000:                           # also refuses "nan"
            raise MenuAdminError(f"{part['ingredient_name']}: type how much one plate needs.", 422)
        found.append({"ingredient_id": part["_id"], "ingredient_name": part["ingredient_name"], "unit": part.get("unit"), "qty_per_portion": round(qty, 4)})
    return found


def _about(db, *, name, category_id, description, minutes, recipe, own_id=None) -> dict:
    """The checked fields that a new dish and a change of one have in common."""
    name = clean(name, 60)
    if len(name) < 3:
        raise MenuAdminError("Give the dish a name (3 to 60 letters).", 422)
    if any(clean(i["item_name"], 60).lower() == name.lower() and i["_id"] != own_id for i in db["menu_items"].find({}, {"item_name": 1})):
        raise MenuAdminError(f"There is already a dish called {name}. Search for it, also under Not on sale yet.")
    category = db["categories"].find_one({"_id": str(category_id or "")})
    if category is None:
        raise MenuAdminError("Choose a category.", 422)
    try:
        minutes = int(minutes or 0)
    except (TypeError, ValueError):
        minutes = -1
    if not 0 <= minutes <= 240:
        raise MenuAdminError("Cooking time: from 0 to 240 minutes.", 422)
    parts = _recipe(db, recipe)
    return {"item_name": name, "category_id": category["_id"], "category": category["category_name"], "description": clean(description, 200) or None,
            "prep_time_min": minutes or None, "recipe": parts, "recipe_linked": "Yes" if parts else "No"}


def add_dish(db, *, name, category_id, price, branch_ids: list, description=None, minutes=None, recipe=None, by: str = "staff",
             now_fn=now_pkt) -> dict:
    """A new dish, HIDDEN from customers until somebody presses "Put on sale" (set_on_sale)."""
    about, amount, now = _about(db, name=name, category_id=category_id, description=description, minutes=minutes, recipe=recipe), _price(price), now_fn()
    names = {b["_id"]: b["branch_name"] for b in db["branches"].find({"_id": {"$in": list(branch_ids)}}, {"branch_name": 1})}
    if not names:
        raise MenuAdminError("Choose a branch.", 422)
    for _ in range(5):
        last = max((int(d["_id"][4:]) for d in db["menu_items"].find({"added_in_app": True}, {"_id": 1})), default=FIRST_OWN - 1)
        key = f"MENU{last + 1}"
        doc = {"_id": key, "menu_id": key, **about, "base_price_pkr": amount, "currency": "PKR", "item_type": "Food",
               "catalog_status": menu_settings.HIDDEN, "dietary_hint": VEG[""], "allergen_hint": "Not verified", "allergen_verified": "Unverified",
               "service_window": "All day", "slug": f"utg-own-{last + 1}", "data_provenance": "Added in the dashboard", "added_in_app": True,
               "variants": [{"variant_id": f"VAR-{key}-STD", "variant_name": "Regular / Standard", "price_pkr": amount, "shown_in_menu": "Yes",
                             "approved_for_orders": YES}], "addons": [], "aliases": [],
               "branches": [{"branch_id": b, "branch_menu_id": f"{key}-{b[-3:]}", "branch_name": n, "enabled_for_order": PAUSED, "price_pkr": amount,
                             "base_variant_orderable": YES} for b, n in sorted(names.items())],
               "created_at": iso(now), "updated_at": iso(now)}
        doc = {k: v for k, v in doc.items() if v is not None}
        try:
            db["menu_items"].insert_one(doc)
            break
        except DuplicateKeyError:                             # two people added a dish at the same moment
            continue
    else:
        raise MenuAdminError("Please try again.")
    activity.log(db, "menu.added", by=by, ref=key, now=now, detail=f"{doc['item_name']}: PKR {amount:,}, hidden")
    return doc


def _own(db, menu_id) -> dict:
    item = _dish(db, menu_id)
    if not item.get("added_in_app"):
        raise MenuAdminError("Only dishes that were added in the dashboard can be changed here.")
    return item


def edit_dish(db, menu_id: str, *, name, category_id, description=None, minutes=None, recipe=None, by: str = "staff", now_fn=now_pkt) -> dict:
    item, now = _own(db, menu_id), now_fn()
    about = _about(db, name=name, category_id=category_id, description=description, minutes=minutes, recipe=recipe, own_id=item["_id"])
    r = db["menu_items"].update_one({"_id": item["_id"], "updated_at": item["updated_at"]}, {"$set": {**about, "updated_at": iso(now)}})
    if r.matched_count != 1:
        raise MenuAdminError("Somebody just changed the same dish. Look at it again, then retry.")
    activity.log(db, "menu.edited", by=by, ref=item["_id"], now=now, detail=about["item_name"])
    return _dish(db, menu_id)


def set_photo(db, menu_id: str, raw: bytes, *, by: str = "staff") -> None:
    """The photo of ANY dish, also of the original menu. A generated picture never replaces it (app/images.py)."""
    from .images import ImageWriter, to_webp
    item = _dish(db, menu_id)
    try:
        picture = to_webp(raw)
    except Exception:
        raise MenuAdminError("This file is not a photo that can be read. Use a JPG or PNG.", 422)
    ImageWriter(db).put(item["_id"], picture, "upload")
    activity.log(db, "menu.photo", by=by, ref=item["_id"], detail=item["item_name"])


def delete_dish(db, menu_id: str, *, by: str = "staff") -> dict:
    """Only a dish that was never ordered (a typing mistake). An old dish is switched off, so past orders and reports stay right."""
    item = _own(db, menu_id)
    if db["orders"].find_one({"$or": [{"lines.menu_id": item["_id"]}, {"lines.parts.menu_id": item["_id"]}]}, {"_id": 1}):
        raise MenuAdminError("This dish was ordered before. Switch it off instead, so old bills and reports stay right.")
    if db["deals"].find_one({"$or": [{"items.menu_id": item["_id"]}, {"choice_groups.options.menu_id": item["_id"]}]}, {"_id": 1}):
        raise MenuAdminError("This dish is in a deal. Take it out of the deal first.")
    db["menu_items"].delete_one({"_id": item["_id"]})
    db[config.IMAGE_COLLECTION].delete_one({"_id": item["_id"]})
    db[CHANGES].delete_one({"_id": f"menu_items:{item['_id']}"})
    activity.log(db, "menu.deleted", by=by, ref=item["_id"], detail=item["item_name"])
    return item


def set_address(db, branch_id: str, address, *, by: str = "staff", now_fn=now_pkt) -> dict:
    branch = db["branches"].find_one({"_id": branch_id})
    if branch is None:
        raise MenuAdminError("Unknown branch.", 404)
    text = clean(address, 200)
    if not text or len(text) < 8:
        raise MenuAdminError("Write the full address customers should see.", 422)
    new = _save(db, "branches", branch, {"address_demo": text}, by, now_fn())
    activity.log(db, "branch.address", by=by, branch_id=branch_id, ref=branch_id, now=now_fn(), detail=text)
    return new


def refresh_search(db) -> None:
    """The AI's search texts hold prices too: renew them in the background (nothing waits for it; it never fails loudly)."""
    if config.AUTO_REINDEX:
        import threading

        from .embeddings import reindex_in_background
        threading.Thread(target=reindex_in_background, args=(db,), daemon=True).start()
