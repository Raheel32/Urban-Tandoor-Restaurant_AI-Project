"""Deals and combos (app/deals.py): only approved deals can be ordered, choices (which drink), branches / days / times,
every part must be orderable and in stock, the "switch to the deal" offer, orders / bills / receipts with the parts, the chat
tools, the app API, the menu reload keeping the staff's changes, and the staff screen."""
from datetime import datetime

import pytest

from app import bills as bil
from app import deals as dls
from app import orders as svc
from app.ingest import ingest
from chatbot import suggest
from chatbot.cart import Cart, CartError
from chatbot.catalog import Catalog
from chatbot.clock import PKT
from chatbot.tools import ToolBox
from tests.test_chat_api import PICKUP, api, chat_with_biryani, llm, new_chat  # noqa: F401  (fixtures)

PECHS, GULSHAN = "UTG-KHI-001", "UTG-KHI-002"
TUE_3PM = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)          # a Tuesday


def now():
    return TUE_3PM


def approve(db, deal_id="DEAL002"):
    return dls.set_status(db, Catalog(db), deal_id, dls.APPROVED, by="Asif", now_fn=now)


def lunch_deal(db, **changes):
    details = dict(name="Lunch Deal", price_pkr=500, items=[{"menu_id": "MENU001", "qty": 1}],
                   choice_groups_in=[{"label": "Drink", "qty": 1, "options": ["MENU032", "MENU029"]}],
                   start_time="12:00", end_time="16:00", status=dls.APPROVED, by="Asif", now_fn=now)
    details.update(changes)
    return dls.save_deal(db, Catalog(db), **details)


def cart_at(db, branch="PECHS", at=now):
    cart = Cart(Catalog(db), at)
    cart.set_branch(branch)
    return cart


# ------------------------------------------------------------------ what can be ordered
def test_draft_deals_cannot_be_ordered_but_approved_ones_can(db):
    cart = cart_at(db)
    with pytest.raises(CartError, match="not on offer yet"):
        cart.add_deal("DEAL002")
    approve(db)
    cart = cart_at(db)
    line, _ = cart.add_deal("DEAL002")
    assert (line.item_name, line.unit_price, line.variant_name) == ("Biryani Duo", 1090, "Deal")
    assert [(p["item_name"], p["qty"]) for p in line.deal["parts"]] == [("Chicken Biryani", 2), ("Soft Drink Can", 2)]
    summary = cart.summary()["lines"][0]
    assert summary["deal_id"] == "DEAL002" and summary["includes"] == ["2 x Chicken Biryani", "2 x Soft Drink Can"]
    cart.add_deal("DEAL002")
    assert len(cart.lines) == 1 and cart.lines[0].qty == 2 and cart.subtotal() == 2180


def test_choices_times_days_and_branches(db):
    deal = lunch_deal(db)
    assert deal["deal_id"] == "DEAL007" and deal["service_window"] == "12:00-16:00"
    cart = cart_at(db)
    with pytest.raises(CartError, match="choose the Drink \\(Soft Drink Can, Mint Margarita\\)"):
        cart.add_deal("DEAL007")
    line, _ = cart.add_deal("DEAL007", choices=["MENU029"])
    assert line.deal["choices"] == ["MENU029"] and line.deal["parts"][-1]["item_name"] == "Mint Margarita"
    evening = cart_at(db, at=lambda: TUE_3PM.replace(hour=19))
    with pytest.raises(CartError, match="runs only 12:00-16:00"):
        evening.add_deal("DEAL007", choices=["MENU032"])
    lunch_deal(db, deal_id="DEAL007", days=["fri", "sat"])
    with pytest.raises(CartError, match="runs only Fri, Sat"):
        cart_at(db).add_deal("DEAL007", choices=["MENU032"])
    lunch_deal(db, deal_id="DEAL007", branches="Gulshan-e-Iqbal")
    with pytest.raises(CartError, match="not offered at PECHS"):
        cart_at(db).add_deal("DEAL007", choices=["MENU032"])
    assert cart_at(db, "Gulshan").add_deal("DEAL007", choices=["MENU032"])[0].unit_price == 500


def test_every_part_must_be_orderable_and_in_stock(db):
    approve(db, "DEAL005")                                # Family Pakistani Feast has Plain Naan, still a draft dish
    with pytest.raises(CartError, match="Plain Naan is not available for ordering yet"):
        cart_at(db).add_deal("DEAL005")
    approve(db)
    recipe = db.menu_items.find_one({"_id": "MENU001"})["recipe"]
    db.branch_stock.update_one({"_id": f"{PECHS}:{recipe[0]['ingredient_id']}"}, {"$set": {"available": 0.0}})
    with pytest.raises(CartError, match="Biryani Duo cannot be added right now: not enough stock"):
        cart_at(db).add_deal("DEAL002")


def test_bad_deals_are_refused_by_the_editor(db):
    with pytest.raises(dls.DealError, match="at least two things"):
        dls.save_deal(db, Catalog(db), name="Just tea", price_pkr=100, items=[{"menu_id": "MENU030", "qty": 1}])
    with pytest.raises(dls.DealError, match="was not found"):
        dls.save_deal(db, Catalog(db), name="Mystery", price_pkr=100, items=[{"menu_id": "MENU999", "qty": 2}])
    with pytest.raises(dls.DealError, match="24-hour"):
        lunch_deal(db, start_time="noon", end_time="4")


# ------------------------------------------------------------------ the switch offer
def test_the_cart_is_offered_the_cheaper_deal_and_switches_only_on_yes(db):
    approve(db)
    cart = cart_at(db)
    cart.add_item("MENU001", 2)
    assert suggest.deal_hint(cart.catalog, cart, now_fn=now) is None          # no drinks yet: not the deal
    cart.add_item("MENU032", 3)
    hint = suggest.deal_hint(cart.catalog, cart, now_fn=now)
    assert hint["deal_id"] == "DEAL002" and hint["saving_pkr"] == 50              # 2 x 420 + 2 x 150 = 1,140 vs 1,090
    assert cart.subtotal() == 1290                                               # nothing changed yet
    line, saving = cart.swap_into_deal("DEAL002")
    assert saving == 50 and cart.subtotal() == 1240 and line.item_name == "Biryani Duo"
    assert [(ln.item_name, ln.qty) for ln in cart.lines] == [("Soft Drink Can", 1), ("Biryani Duo", 1)]
    assert suggest.deal_hint(cart.catalog, cart, now_fn=now) is None


def test_dishes_with_notes_or_add_ons_are_not_swapped(db):
    approve(db)
    cart = cart_at(db)
    cart.add_item("MENU001", 2, notes="extra raita")
    cart.add_item("MENU032", 2)
    assert suggest.deal_hint(cart.catalog, cart, now_fn=now) is None
    with pytest.raises(CartError, match="does not have the dishes"):
        cart.swap_into_deal("DEAL002")


def test_the_upsell_knows_the_deal_has_a_drink(db):
    approve(db)
    cart = cart_at(db)
    cart.add_deal("DEAL002")
    offer = suggest.upsell(db, cart.catalog, cart, now_fn=now)
    assert offer is None or offer["kind"] == "dessert"


# ------------------------------------------------------------------ orders, kitchen, bill, receipt
def test_a_deal_order_reserves_every_part_and_shows_them(db):
    approve(db)
    o = svc.create_order(db, branch="PECHS", order_type="pickup", customer_name="Ali", phone="0300 1234567",
                         items=[{"deal_id": "DEAL002", "quantity": 1}], now_fn=now)
    line = o["lines"][0]
    assert line["deal_id"] == "DEAL002" and line["line_total_pkr"] == 1090 and o["total_pkr"] == 1090
    assert [p["item_name"] for p in line["parts"]] == ["Chicken Biryani", "Soft Drink Can"]
    assert o["reserved_stock"]                                                  # the biryani's ingredients
    assert svc.customer_view(o)["items"] == ["1 x Biryani Duo (2 x Chicken Biryani, 2 x Soft Drink Can)"]
    bill = bil.create_bill(db, order_nos=[o["order_no"]], now_fn=now)
    assert "    2 x Chicken Biryani" in bil.receipt_text(bill)
    assert bil.customer_receipt(bill)["lines"][0]["includes"] == ["2 x Chicken Biryani", "2 x Soft Drink Can"]
    assert dls.sales(db, "DEAL002", "2026-11-01") == {"qty": 1, "revenue_pkr": 1090}
    with pytest.raises(dls.DealError, match="Pause it instead"):
        dls.delete_deal(db, Catalog(db), "DEAL002")


def test_an_order_with_a_deal_and_a_dish_together(db):
    approve(db)
    o = svc.create_order(db, branch="PECHS", order_type="pickup", customer_name="Ali", phone="0300 1234567",
                         items=[{"deal_id": "DEAL002", "quantity": 1}, {"menu_id": "MENU001", "quantity": 1}], now_fn=now)
    assert [ln["item_name"] for ln in o["lines"]] == ["Biryani Duo", "Chicken Biryani"] and o["total_pkr"] == 1510
    assert o["estimated_minutes"]


def test_reloading_the_menu_file_keeps_the_staffs_deals(db, workbooks):
    approve(db)
    lunch_deal(db)
    ingest(db, *workbooks, skip_embeddings=True)
    assert dls.get(db, "DEAL002")["approval_status"] == dls.APPROVED and dls.get(db, "DEAL007")


# ------------------------------------------------------------------ the chat tools
def test_the_chat_tools(db):
    tb = ToolBox(db, now_fn=now)
    listed = tb.call("get_deals", {})
    assert listed["deals"] and not any(d["can_order"] for d in listed["deals"]) and "No deal" in listed["important"]
    assert listed["deals"][0]["status"] == "planned deal, not on offer yet"
    approve(db)
    lunch_deal(db)
    tb.catalog.invalidate()                           # another process changed the deals: its 30-second cache refreshes
    tb.call("set_branch", {"branch": "PECHS"})
    listed = tb.call("get_deals", {})
    lunch = next(d for d in listed["deals"] if d["deal_id"] == "DEAL007")
    assert lunch["can_order"] and lunch["choices"][0]["options"] == ["Soft Drink Can (MENU032)", "Mint Margarita (MENU029)"]
    assert "choose the Drink" in tb.call("add_deal_to_cart", {"deal_id": "DEAL007"})["error"]
    added = tb.call("add_deal_to_cart", {"deal_id": "DEAL007", "choices": ["MENU032"]})
    assert added["includes"] == ["1 x Chicken Biryani", "1 x Soft Drink Can"]
    tb.call("clear_cart", {})
    dls.set_status(db, tb.catalog, "DEAL007", dls.PAUSED)    # else the Lunch Deal (saves 70 each) would be the offer
    tb.call("add_to_cart", {"menu_id": "MENU001", "quantity": 2})
    r = tb.call("add_to_cart", {"menu_id": "MENU032", "quantity": 2})
    assert "Biryani Duo (DEAL002)" in r["deal_saving"]
    switched = tb.call("switch_to_deal", {"deal_id": "DEAL002"})
    assert switched["saving_pkr"] == 50 and switched["cart"]["subtotal_pkr"] == 1090
    review = tb.call("review_order", {"order_type": "pickup", "customer_name": "Ali", "phone": "03001234567"})["review"]
    assert review["items"] == ["1 x Biryani Duo (2 x Chicken Biryani, 2 x Soft Drink Can) = PKR 1090"]


# ------------------------------------------------------------------ the app API
def test_the_app_lists_adds_switches_and_orders_deals(api, db):
    assert api.get("/chat/deals", params={"branch": "PECHS"}).json() == []      # only approved deals are listed
    approve(db)
    deals = api.get("/chat/deals", params={"branch": "PECHS"}).json()
    assert [(d["deal_id"], d["price_pkr"], d["normal_price_pkr"], d["saving_pkr"], d["can_order"]) for d in deals] == \
        [("DEAL002", 1090, 1140, 50, True)]
    sid, _ = chat_with_biryani(api)                                              # 2 x biryani
    r = api.post(f"/chat/{sid}/cart/add", json={"menu_id": "MENU032", "quantity": 2}).json()
    assert r["suggestions"]["deal_hint"]["deal_id"] == "DEAL002"
    switched = api.post(f"/chat/{sid}/cart/deal/switch", json={"deal_id": "DEAL002"}).json()
    assert "you save Rs 50" in switched["message"] and switched["cart"]["subtotal_pkr"] == 1090
    line = switched["cart"]["lines"][0]
    assert line["deal_id"] == "DEAL002" and line["includes"][0] == "2 x Chicken Biryani" and line["image"] is None
    again = api.post(f"/chat/{sid}/cart/deal", json={"deal_id": "DEAL002", "quantity": 1}).json()
    assert again["cart"]["lines"][0]["qty"] == 2
    assert api.post(f"/chat/{sid}/cart/deal", json={"deal_id": "DEAL001"}).status_code == 422     # a draft
    review = api.post(f"/chat/{sid}/checkout/review", json=PICKUP).json()
    assert review["card"]["lines"][0]["includes"] == ["2 x Chicken Biryani", "2 x Soft Drink Can"]
    order = api.post(f"/chat/{sid}/checkout/place", json={"token": review["token"]}).json()["order"]
    assert order["lines"][0]["includes"] and order["total_pkr"] == 2180


# ------------------------------------------------------------------ the staff screen
def test_the_deals_screen(monkeypatch, db):
    from tests.staffkit import open_staff_app
    at = open_staff_app(monkeypatch, db, username="asif", name="Asif", role="manager")
    at.sidebar.radio(key="view").set_value("Deals").run()
    assert not at.exception and "Biryani Duo (DEAL002)" in str(at.dataframe[0].value)
    at.selectbox(key="deal_pick").set_value("DEAL002").run()
    at.button(key="deal_Approved_DEAL002").click().run()
    assert not at.exception and dls.get(db, "DEAL002")["approval_status"] == dls.APPROVED
    assert "Customers can order it" in at.success[0].value
    cashier = open_staff_app(monkeypatch, db, username="sana", name="Sana", role="cashier")
    assert "Deals" not in cashier.sidebar.radio(key="view").options
