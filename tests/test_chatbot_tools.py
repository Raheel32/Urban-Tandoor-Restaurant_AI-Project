"""Tools and cart rules, tested against the real data (in-memory MongoDB)."""
from datetime import datetime

import pytest

from chatbot.cart import Cart, CartError
from chatbot.catalog import Catalog, keyword_score
from chatbot.clock import PKT
from chatbot.tools import TOOL_SPECS, ToolBox

PECHS, GULSHAN = "UTG-KHI-001", "UTG-KHI-002"


@pytest.fixture()
def tb(db):
    box = ToolBox(db, now_fn=lambda: datetime(2026, 11, 17, 15, 0, tzinfo=PKT))
    return box


def orderable(db):
    return [i for i in db.menu_items.find() if any(b.get("enabled_for_order") == "Yes" for b in i["branches"])]


def draft(db):
    return next(i for i in db.menu_items.find() if i.get("catalog_status", "").startswith("Draft"))


def set_stock(db, branch, ingredient, value):
    db.branch_stock.update_one({"_id": f"{branch}:{ingredient}"}, {"$set": {"available": value}})


# ------------------------------------------------------------------ matching / search
def test_roman_urdu_and_typos_match_the_right_dish(db):
    cat = Catalog(db)
    biryani = cat.get("MENU001")
    assert keyword_score("chikkan biryani", biryani) >= 0.9          # alias stored in the data
    assert keyword_score("price of chicken biryani please", biryani) == 1.0
    assert keyword_score("chiken biriyani", biryani) >= 0.8           # misspelling
    assert keyword_score("quantum physics", biryani) < 0.3


def test_search_finds_dish_and_marks_orderable_branches(tb):
    out = tb.call("search_menu", {"query": "chicken biryani", "limit": 3})
    assert out["results"][0]["menu_id"] == "MENU001"
    assert out["results"][0]["price_pkr"] == 420 and set(out["results"][0]["orderable_at"]) == {"PECHS", "Gulshan-e-Iqbal"}


def test_search_filters(tb):
    veg = tb.call("search_menu", {"dietary": "vegetarian", "limit": 15})
    assert veg["results"] and all("Non" not in r["dietary"] for r in veg["results"])
    assert any("unverified" in n.lower() or "not verified" in n.lower() for n in veg["notes"])
    non_veg = tb.call("search_menu", {"dietary": "non_vegetarian", "limit": 15})
    assert all(r["dietary"] == "Non-Vegetarian" for r in non_veg["results"])
    cheap = tb.call("search_menu", {"max_price": 300, "limit": 15})
    assert cheap["results"] and all(r["price_pkr"] <= 300 for r in cheap["results"])
    only = tb.call("search_menu", {"only_orderable": True, "limit": 15})
    assert only["results"] and all(r["orderable_at"] for r in only["results"])
    bbq = tb.call("search_menu", {"category": "bbq", "limit": 15})
    assert bbq["results"] and all(r["category"] == "BBQ" for r in bbq["results"])


def test_search_with_no_match_says_so(tb):
    out = tb.call("search_menu", {"query": "xyzzy plugh"})
    assert out["count"] == 0 and any("No matching" in n for n in out["notes"])


def test_semantic_failure_degrades_to_name_matching_and_is_not_retried_every_time(db):
    calls = []

    def broken():
        calls.append(1)
        raise RuntimeError("no api key")
    box = ToolBox(db, embedder_factory=broken)
    out = box.call("search_menu", {"query": "something spicy with rice"})       # vague -> needs embeddings
    assert any("unavailable" in n for n in out["notes"]) and len(calls) == 1
    box.call("search_menu", {"query": "something sweet and cold"})              # circuit breaker: no second attempt
    assert len(calls) == 1


def test_exact_name_match_never_calls_the_embedding_api(db):
    calls = []
    box = ToolBox(db, embedder_factory=lambda: calls.append(1))
    for q in ("chicken biryani", "chikkan biryani", "price of chicken biryani"):
        assert box.call("search_menu", {"query": q})["results"][0]["menu_id"] == "MENU001"
    assert calls == []


# ------------------------------------------------------------------ details
def test_item_details_contains_recipe_and_safety_notes(tb):
    d = tb.call("get_item_details", {"menu_id": "MENU001"})
    assert d["name"] == "Chicken Biryani" and d["price_pkr"] == 420
    assert {r["ingredient"] for r in d["recipe_per_portion"]} >= {"Chicken bone-in", "Rice basmati"}
    assert all(r["unit"] for r in d["recipe_per_portion"])
    assert "UNVERIFIED" in d["allergen_note"]
    assert d["sizes"][0]["orderable"] is True
    assert any(a["selectable"] for a in d["add_ons"])


def test_details_by_name_and_unknown(tb):
    assert tb.call("get_item_details", {"menu_id": "chicken biryani"})["menu_id"] == "MENU001"
    assert "not found" in tb.call("get_item_details", {"menu_id": "unicorn stew"})["error"]


def test_draft_dishes_can_be_described_but_say_they_are_not_orderable(tb, db):
    d = tb.call("get_item_details", {"menu_id": draft(db)["menu_id"]})
    assert d["orderable_at"] == [] and "cannot be ordered" in d["ordering_note"]


# ------------------------------------------------------------------ availability / deals / info
def test_availability_statuses(tb, db):
    a = tb.call("check_availability", {"menu_id": "MENU001"})
    assert {b["status"] for b in a["branches"]} == {"AVAILABLE"} and all(b["portions_available_now"] > 0 for b in a["branches"])
    assert tb.call("check_availability", {"menu_id": draft(db)["menu_id"]})["branches"][0]["status"] == "DISABLED"
    set_stock(db, PECHS, "ING002", 0)
    only_pechs = tb.call("check_availability", {"menu_id": "MENU001", "branch": "pechs"})
    assert only_pechs["branches"][0]["status"] == "OUT_OF_STOCK" and len(only_pechs["branches"]) == 1
    assert "Unknown branch" in tb.call("check_availability", {"menu_id": "MENU001", "branch": "Lahore"})["error"]


def test_deals_are_flagged_as_drafts_with_savings(tb):
    out = tb.call("get_deals")
    assert len(out["deals"]) == 6 and "No deal can be ordered" in out["important"]       # tests/test_deals.py: approved
    assert all(d["status"] == "planned deal, not on offer yet" and not d["can_order"] for d in out["deals"])
    duo = next(d for d in out["deals"] if d["name"] == "Biryani Duo")
    assert duo["deal_price_pkr"] == 1090 and duo["items_priced_separately_pkr"] == 2 * 420 + 2 * next(
        x for x in [tb.catalog.get("MENU032")["base_price_pkr"]])
    assert duo["saving_pkr"] == duo["items_priced_separately_pkr"] - 1090


def test_restaurant_info_exposes_unconfirmed_rules(tb):
    info = tb.call("get_restaurant_info")
    assert {b["name"] for b in info["branches"]} == {"PECHS", "Gulshan-e-Iqbal"}
    tax = next(r for r in info["rules"] if r["topic"] == "Tax treatment")
    assert tax["value"] == "Not configured"


# ------------------------------------------------------------------ dispatcher safety
def test_dispatcher_never_raises(tb, monkeypatch):
    assert "Unknown tool" in tb.call("hack_the_planet", {})["error"]
    assert "Invalid arguments" in tb.call("search_menu", {"price": 1})["error"]           # unexpected argument
    assert "Invalid arguments" in tb.call("get_item_details", {})["error"]                 # missing argument
    monkeypatch.setattr(tb.catalog, "items", lambda: (_ for _ in ()).throw(RuntimeError("db down")))
    assert "failed" in tb.call("search_menu", {"query": "x"})["error"]


def test_no_tool_lets_the_model_set_a_price():
    for spec in TOOL_SPECS:
        assert not any("price" in p and spec["name"] in ("add_to_cart", "remove_from_cart")
                       for p in spec["parameters"].get("properties", {}))


# ------------------------------------------------------------------ cart
def cart_for(db, branch=PECHS, now=None):
    c = Cart(Catalog(db), now_fn=lambda: now or datetime(2026, 11, 17, 15, 0, tzinfo=PKT))
    c.set_branch(branch)
    return c


def test_branch_is_required_and_resolved_by_name(db):
    c = Cart(Catalog(db))
    with pytest.raises(CartError, match="choose a branch"):
        c.add_item("MENU001")
    assert c.set_branch("pechs")["_id"] == PECHS
    assert c.set_branch("Gulshan")["_id"] == GULSHAN
    with pytest.raises(CartError, match="Unknown branch"):
        c.set_branch("Lahore")


def test_add_merge_and_totals(db):
    c = cart_for(db)
    line, _ = c.add_item("MENU001", 2)
    assert line.unit_price == 420 and c.subtotal() == 840
    c.add_item("MENU001", 1)                                      # same dish merges
    assert len(c.lines) == 1 and c.lines[0].qty == 3 and c.subtotal() == 1260
    c.add_item("MENU001", 1, notes="less spicy")                  # different notes -> new line
    assert len(c.lines) == 2 and c.summary()["items_count"] == 4
    s = c.summary()
    assert s["subtotal_pkr"] == 1680 and "NOT PLACED" in s["order_status"] and "taxes" in s["not_included"]


def test_addons_change_the_price_and_warn_when_pending(db):
    c = cart_for(db)
    line, warnings = c.add_item("MENU001", 1, addon_ids=["ADD006"])           # Extra Naan, PKR 80
    assert line.unit_total == 500 and c.subtotal() == 500
    assert any("awaiting kitchen confirmation" in w for w in warnings)
    with pytest.raises(CartError, match="cannot be selected"):
        c.add_item("MENU001", 1, addon_ids=["ADD999"])


def test_quantity_validation(db):
    c = cart_for(db)
    for bad in (0, -1, 21, 1.5, "abc", None):
        with pytest.raises(CartError):
            c.add_item("MENU001", bad)
    assert c.add_item("MENU001", "2")[0].qty == 2                  # numeric strings are fine
    with pytest.raises(CartError, match="At most 20"):
        c.add_item("MENU001", 19)


def test_draft_dishes_cannot_be_ordered(db):
    c = cart_for(db)
    with pytest.raises(CartError, match="not available for ordering yet"):
        c.add_item(draft(db)["menu_id"])
    with pytest.raises(CartError, match="not found"):
        c.add_item("MENU_NOPE")


def test_only_approved_sizes_and_unselectable_addons_are_blocked(db):
    db.menu_items.update_one({"_id": "MENU001"}, {"$push": {
        "variants": {"variant_id": "VAR-LARGE", "variant_name": "Large", "price_pkr": 700, "approved_for_orders": "No"},
        "addons": {"addon_id": "ADD-X", "addon_name": "Mystery", "price_pkr": 10, "selectable": "No"}}})
    c = Cart(Catalog(db, ttl_seconds=0))
    c.set_branch("pechs")
    with pytest.raises(CartError, match="Large size .* not available"):
        c.add_item("MENU001", 1, variant_id="VAR-LARGE")
    with pytest.raises(CartError, match="cannot be selected"):
        c.add_item("MENU001", 1, addon_ids=["ADD-X"])
    assert c.add_item("MENU001", 1)[0].variant_id == "VAR-MENU001-STD"          # the single approved size is auto-chosen


def test_multiple_approved_sizes_require_a_choice(db):
    db.menu_items.update_one({"_id": "MENU001"}, {"$push": {"variants": {
        "variant_id": "VAR-LARGE", "variant_name": "Large", "price_pkr": 700, "approved_for_orders": "Yes"}}})
    c = Cart(Catalog(db, ttl_seconds=0))
    c.set_branch("pechs")
    with pytest.raises(CartError, match="Which size"):
        c.add_item("MENU001", 1)
    line, _ = c.add_item("MENU001", 1, variant_id="VAR-LARGE")
    assert line.unit_price == 700


def test_stock_limit_for_a_single_dish(db):
    set_stock(db, PECHS, "ING002", 0.5)                            # chicken: 0.25 kg per biryani -> 2 portions
    c = cart_for(db)
    with pytest.raises(CartError, match="Only 2 more"):
        c.add_item("MENU001", 3)
    c.add_item("MENU001", 2)
    with pytest.raises(CartError, match="cannot be added right now: not enough stock"):    # cart already holds the max
        c.add_item("MENU001", 1)
    assert c.lines[0].qty == 2
    set_stock(db, PECHS, "ING002", 0)
    with pytest.raises(CartError, match="not enough stock"):
        cart_for(db).add_item("MENU001", 1)


def test_stock_is_checked_for_the_whole_cart_not_per_line(db):
    box = {i["menu_id"]: i for i in orderable(db)}
    shared = None
    for mid, other in box.items():
        if mid == "MENU001":
            continue
        common = {r["ingredient_id"] for r in box["MENU001"]["recipe"]} & {r["ingredient_id"] for r in other["recipe"]}
        if common:
            shared, other_id = sorted(common)[0], mid
            break
    assert shared, "need two orderable dishes that share an ingredient"
    a = next(r["qty_per_portion"] for r in box["MENU001"]["recipe"] if r["ingredient_id"] == shared)
    b = next(r["qty_per_portion"] for r in box[other_id]["recipe"] if r["ingredient_id"] == shared)
    set_stock(db, PECHS, shared, max(a, b) + min(a, b) / 2)        # enough for either dish alone, not for both
    c = cart_for(db)
    c.add_item("MENU001", 1)
    with pytest.raises(CartError, match="cannot be added right now|Only 0"):
        c.add_item(other_id, 1)


def test_branch_cannot_change_while_cart_has_items(db):
    c = cart_for(db)
    c.add_item("MENU001", 1)
    with pytest.raises(CartError, match="Clear the cart"):
        c.set_branch("gulshan")
    c.clear()
    assert c.branch_name == "PECHS" and c.set_branch("gulshan")["_id"] == GULSHAN


def test_remove_and_clear(db):
    c = cart_for(db)
    c.add_item("MENU001", 3)
    assert "2 left" in c.remove("L1", 1) or "left" in c.remove("L1", 0 + 1)
    c.remove("l1")                                                  # case-insensitive, removes the whole line
    assert not c.lines
    with pytest.raises(CartError, match="no cart line"):
        c.remove("L9")


def test_service_window_warning_for_breakfast_items(db):
    item = next((i for i in orderable(db) if "06:00" in (i.get("service_window") or "")), None)
    if item is None:
        pytest.skip("no orderable breakfast-window item in the data")
    _, late = cart_for(db, now=datetime(2026, 11, 17, 15, 0, tzinfo=PKT)).add_item(item["menu_id"], 1)
    _, early = cart_for(db, now=datetime(2026, 11, 17, 8, 0, tzinfo=PKT)).add_item(item["menu_id"], 1)
    assert any("outside that time" in w for w in late) and not early


def test_cart_tools_end_to_end(tb):
    assert "choose a branch" in tb.call("add_to_cart", {"menu_id": "MENU001"})["error"]
    assert tb.call("set_branch", {"branch": "PECHS"})["branch"] == "PECHS"
    out = tb.call("add_to_cart", {"menu_id": "chicken biryani", "quantity": 2})      # name works too
    assert out["cart"]["subtotal_pkr"] == 840
    assert tb.call("view_cart")["items_count"] == 2
    assert tb.call("remove_from_cart", {"line_id": "L1", "quantity": 1})["cart"]["subtotal_pkr"] == 420
    assert tb.call("clear_cart")["branch"] == "PECHS" and tb.call("view_cart")["cart"] == "empty"
