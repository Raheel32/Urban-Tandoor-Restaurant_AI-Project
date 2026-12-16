"""Phase 10 - "goes well with" (app/pairings.py, docs/PAIRINGS.md): the drink / dessert suggestion prefers what people
order TOGETHER with the dishes in the cart, from the branch's real orders; with thin data it falls back to best sellers."""
from datetime import datetime, timedelta

from app import config
from app import orders as svc
from app import pairings as prs
from chatbot import suggest
from chatbot.cart import Cart
from chatbot.catalog import Catalog
from chatbot.clock import PKT

T0 = datetime(2026, 12, 10, 15, 0, tzinfo=PKT)
PECHS = "UTG-KHI-001"
BIRYANI, ZINGER, KARAHI = "MENU001", "MENU011", "MENU002"
MANGO, MINT = "MENU028", "MENU029"


def at(days=0, hours=0):
    return lambda: T0 + timedelta(days=days, hours=hours)


def place(db, items, n, days=-1, branch="PECHS"):
    for i in range(n):
        svc.create_order(db, branch=branch, order_type="pickup", customer_name="Ali Khan",
                         phone=f"0300 {1000000 + len(items) * 1000 + i + n * 7:07d}",
                         items=[{"menu_id": m, "quantity": 1} for m in items], now_fn=at(days))


def history(db):
    """Mint Margarita is the branch's best-selling drink (with burgers), but biryani eaters take a Mango Shake."""
    place(db, [ZINGER, MINT], 22)
    place(db, [BIRYANI, MANGO], 10)


def cart_with(db, *menu_ids):
    cart = Cart(Catalog(db), now_fn=at())
    cart.set_branch(PECHS)
    for m in menu_ids:
        cart.add_item(m, 1)
    return cart


# ------------------------------------------------------------------ counting
def test_pairs_are_counted_per_order_once(db):
    history(db)
    place(db, [BIRYANI, BIRYANI, MANGO], 1)                       # 2 x biryani in one order is still one order
    doc = prs.count(db, PECHS, now_fn=at())
    assert doc["orders"] == 33
    pairs = {(p["a"], p["b"]): p["n"] for p in doc["pairs"]}
    assert pairs[(BIRYANI, MANGO)] == 11 and pairs[(ZINGER, MINT)] == 22
    items = {i["menu_id"]: i["n"] for i in doc["items"]}
    assert items[BIRYANI] == 11


def test_cancelled_old_and_other_branch_orders_do_not_count(db):
    place(db, [BIRYANI, MANGO], 3)
    place(db, [BIRYANI, MANGO], 3, days=-100)                     # older than PAIRINGS_DAYS (90)
    place(db, [BIRYANI, MANGO], 3, branch="Gulshan-e-Iqbal")
    o = svc.create_order(db, branch="PECHS", order_type="pickup", customer_name="Ali Khan", phone="0333 1234567",
                         items=[{"menu_id": BIRYANI, "quantity": 1}, {"menu_id": MANGO, "quantity": 1}], now_fn=at(-1))
    db.orders.update_one({"_id": o["order_no"]}, {"$set": {"status": "CANCELLED"}})
    assert prs.count(db, PECHS, now_fn=at())["orders"] == 3


def test_a_pair_needs_enough_orders_together(db):
    history(db)
    place(db, [KARAHI, MANGO], 2)                                  # only twice together: below PAIRINGS_MIN_TOGETHER
    doc = prs.count(db, PECHS, now_fn=at())
    assert not [p for p in doc["pairs"] if KARAHI in (p["a"], p["b"])]


def test_counts_are_saved_and_refreshed_once_a_day(db):
    history(db)
    first = prs.get(db, PECHS, now_fn=at())
    place(db, [BIRYANI, MANGO], 5, days=0)
    assert prs.get(db, PECHS, now_fn=at(hours=5))["orders"] == first["orders"]            # still today's counts
    assert prs.get(db, PECHS, now_fn=at(days=1, hours=1))["orders"] == first["orders"] + 5


# ------------------------------------------------------------------ the suggestion
def test_the_drink_that_goes_with_the_cart_wins_over_the_best_seller(db):
    history(db)
    offer = suggest.upsell(db, Catalog(db), cart_with(db, BIRYANI), now_fn=at())
    assert offer["menu_id"] == MANGO and offer["reason"] == "goes_with" and offer["kind"] == "drink"
    assert offer["text"] == "Chicken Biryani ke saath log aksar Mango Shake lete hain. Aap bhi?"
    burger = suggest.upsell(db, Catalog(db), cart_with(db, ZINGER), now_fn=at())
    assert burger["menu_id"] == MINT and burger["reason"] == "goes_with"


def test_no_pair_for_this_dish_means_the_best_seller(db):
    history(db)
    offer = suggest.upsell(db, Catalog(db), cart_with(db, KARAHI), now_fn=at())
    assert offer["menu_id"] == MINT and offer["reason"] == "best_seller" and offer["text"] == "Saath mein kuch peene ko?"


def test_thin_data_falls_back_to_best_sellers(db, monkeypatch):
    place(db, [BIRYANI, MANGO], 10)                                # only 10 orders: below PAIRINGS_MIN_ORDERS (30)
    place(db, [ZINGER, MINT], 12)
    offer = suggest.upsell(db, Catalog(db), cart_with(db, BIRYANI), now_fn=at())
    assert offer["menu_id"] == MINT and offer["reason"] == "best_seller"
    monkeypatch.setattr(config, "PAIRINGS_MIN_ORDERS", 20)
    db.pairings.delete_many({})
    assert suggest.upsell(db, Catalog(db), cart_with(db, BIRYANI), now_fn=at())["menu_id"] == MANGO


def test_the_old_rules_still_hold(db, monkeypatch):
    history(db)
    # one drink per chat: Mango was offered already -> no second drink
    assert suggest.upsell(db, Catalog(db), cart_with(db, BIRYANI), offered=[MANGO], now_fn=at()) is None
    # already in the cart -> next is a dessert, never the same drink
    offer = suggest.upsell(db, Catalog(db), cart_with(db, BIRYANI, MANGO), now_fn=at())
    assert offer["kind"] == "dessert"
    # cheaper than UPSELL_MIN_PKR is never suggested, however well it pairs
    monkeypatch.setattr(config, "UPSELL_MIN_PKR", 450)
    offer = suggest.upsell(db, Catalog(db), cart_with(db, ZINGER), now_fn=at())
    assert offer["menu_id"] == MANGO                                # Mint (390) is too cheap now
    # switched off -> plain best seller
    monkeypatch.setattr(config, "UPSELL_MIN_PKR", 200)
    monkeypatch.setattr(config, "PAIRINGS_ENABLED", False)
    assert suggest.upsell(db, Catalog(db), cart_with(db, BIRYANI), now_fn=at())["reason"] == "best_seller"


def test_out_of_stock_partner_is_skipped(db):
    history(db)
    db.menu_items.update_one({"_id": MANGO, "branches.branch_id": PECHS},
                             {"$set": {"branches.$.enabled_for_order": False}})         # switched off at this branch
    offer = suggest.upsell(db, Catalog(db), cart_with(db, BIRYANI), now_fn=at())
    assert offer["menu_id"] != MANGO


# ------------------------------------------------------------------ the staff report
def test_report_rows(db):
    history(db)
    rows = prs.report(prs.count(db, PECHS, now_fn=at()), Catalog(db))
    assert rows[0] == {"dish": "Zinger Burger", "goes_with": "Mint Margarita", "orders_together": 22, "share_pct": 100,
                       "reverse_pct": 100}
    assert {"dish": "Chicken Biryani", "goes_with": "Mango Shake", "orders_together": 10, "share_pct": 100,
            "reverse_pct": 100} in rows


def test_pairings_screen(monkeypatch, db):
    from tests.staffkit import open_staff_app
    history(db)
    at_ = open_staff_app(monkeypatch, db, username="asif", name="Asif", role="manager")
    at_.sidebar.radio(key="view").set_value("Pairings").run()
    assert not at_.exception
    table = str(at_.dataframe[0].value)
    assert "Zinger Burger" in table and "Mint Margarita" in table
    at_.button(key="pr_again").click().run()
    assert not at_.exception and any("Counted again" in s.value for s in at_.success)
    cashier = open_staff_app(monkeypatch, db, username="sana", name="Sana", role="cashier")
    assert "Pairings" not in cashier.sidebar.radio(key="view").options
