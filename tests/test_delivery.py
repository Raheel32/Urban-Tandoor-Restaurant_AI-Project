"""Delivery areas (app/delivery.py): the sample areas, finding the area in an address, the fee / minimum / free delivery, the
branch that delivers there, moving a cart to that branch, the chat tool, the app API and the staff screen."""
from datetime import datetime

import pytest

from app import config
from app import delivery as dlv
from app import orders as svc
from chatbot.cart import Cart, CartError
from chatbot.catalog import Catalog
from chatbot.clock import PKT
from chatbot.tools import ToolBox
from tests.test_chat_api import PICKUP, api, chat_with_biryani, llm, new_chat, register  # noqa: F401  (fixtures)

PECHS, GULSHAN = "UTG-KHI-001", "UTG-KHI-002"
T0 = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)


def now():
    return T0


def order(db, qty=2, **changes):
    details = dict(branch="PECHS", order_type="delivery", customer_name="Ali Khan", phone="0300 1234567",
                   address="House 12, Street 4, Block 6, PECHS", items=[{"menu_id": "MENU001", "quantity": qty}])
    details.update(changes)
    return svc.create_order(db, now_fn=now, **details)


# ------------------------------------------------------------------ the sample areas
def test_sample_areas_are_added_once(db):
    zones = dlv.list_zones(db)
    assert {z["branch_id"] for z in zones} == {PECHS, GULSHAN} and len(zones) == 18
    pechs = next(z for z in zones if z["area"] == "PECHS")
    assert (pechs["fee_pkr"], pechs["min_order_pkr"], pechs["free_above_pkr"], pechs["eta_minutes"]) == (100, 800, 2500, 30)
    assert pechs["sample"] is True and pechs["active"] is True
    db["delivery_zones"].delete_many({})
    assert dlv.ensure_sample_zones(db) == 0 and dlv.list_zones(db) == []      # staff deleted them: they stay deleted


@pytest.mark.parametrize("address,area", [
    ("House 7, Block 13-D, Gulshan-e-Iqbal", "Gulshan-e-Iqbal"),
    ("flat 3 gulshan block 2", "Gulshan-e-Iqbal"),
    ("B-12, Block 7, Gulistan-e-Jauhar", "Gulistan-e-Johar"),      # not "Gulshan": the longest spelling wins
    ("House 5, DHA Phase 6, Karachi", "DHA"),
    ("Plot 4, Tariq Road, near Liberty", "Tariq Road"),
    ("street 9, FB Area block 16", "Federal B Area"),
])
def test_the_area_is_found_in_the_address(db, address, area):
    assert dlv.quote(db, address=address)["area"] == area


def test_unknown_or_missing_area(db):
    with pytest.raises(dlv.DeliveryError) as missing:
        dlv.quote(db, address="House 1, Street 2, Karachi")
    assert missing.value.code == "no_area" and "Which area" in str(missing.value)
    with pytest.raises(dlv.DeliveryError) as unknown:
        dlv.quote(db, area="Hyderabad")
    assert unknown.value.code == "unknown_area" and "PECHS" in str(unknown.value)


def test_fee_minimum_and_free_delivery(db):
    q = dlv.quote(db, area="nipa", subtotal=1000)
    assert (q["area"], q["branch_id"], q["fee_pkr"], q["short_for_free_pkr"], q["short_for_min_pkr"]) == \
        ("NIPA", GULSHAN, 100, 1500, 0)
    free = dlv.quote(db, area="NIPA", subtotal=2500)
    assert free["free"] is True and free["fee_pkr"] == 0 and free["usual_fee_pkr"] == 100
    assert dlv.quote(db, area="Clifton", subtotal=900)["short_for_min_pkr"] == 600


# ------------------------------------------------------------------ orders
def test_a_delivery_order_gets_the_areas_fee_and_time(db):
    o = order(db)                                                       # 2 x 420 = 840
    assert o["delivery_fee_pkr"] == 100 and o["total_pkr"] == 940 and o["delivery_minutes"] == 30
    assert o["delivery"]["area"] == "PECHS" and o["delivery"]["zone_id"] == f"{PECHS}:pechs"
    view = svc.customer_view(o)
    assert view["delivery_area"] == "PECHS" and view["delivery_minutes"] == 30
    free = order(db, qty=6, phone="0300 7654321")                       # 2,520: free delivery
    assert free["delivery_fee_pkr"] == 0 and free["total_pkr"] == 2520


def test_an_order_must_come_from_the_branch_that_delivers_there(db):
    with pytest.raises(svc.OrderError) as wrong:
        order(db, address="House 7, Block 13-D, Gulshan-e-Iqbal")
    assert wrong.value.status == 409 and "delivered from our Gulshan-e-Iqbal branch" in str(wrong.value)
    ok = order(db, branch="Gulshan-e-Iqbal", address="House 7, Block 13-D, Gulshan-e-Iqbal")
    assert ok["branch_id"] == GULSHAN and ok["delivery"]["area"] == "Gulshan-e-Iqbal"


def test_minimum_order_paused_area_and_an_area_picked_by_name(db):
    with pytest.raises(svc.OrderError, match="minimum order of PKR 1,500"):
        order(db, qty=2, address="House 2, Block 4, Clifton")
    dlv.set_active(db, f"{PECHS}:pechs", False, by="Asif")
    with pytest.raises(svc.OrderError, match="paused"):
        order(db)
    dlv.set_active(db, f"{PECHS}:pechs", True, by="Asif")
    picked = order(db, qty=3, area="Karsaz", address="House 12, Street 4, near the bridge")   # picked from the app's list
    assert picked["delivery"]["area"] == "Karsaz" and picked["delivery_fee_pkr"] == 150


def test_pickup_and_dine_in_ignore_the_areas(db):
    assert order(db, order_type="pickup", address=None)["delivery_fee_pkr"] is None


# ------------------------------------------------------------------ staff changes
def test_staff_add_change_and_import_areas(db):
    z = dlv.save_zone(db, branch="PECHS", area="Khadda Market", aliases="khadda, khadda market", fee_pkr="180",
                      min_order_pkr=900, free_above_pkr="", eta_minutes=40, by="Asif")
    assert z["zone_id"] == f"{PECHS}:khadda-market" and z["free_above_pkr"] is None and z["sample"] is False
    with pytest.raises(dlv.DeliveryError, match="already a spelling of PECHS"):
        dlv.save_zone(db, branch="Gulshan", area="Somewhere", aliases="pechs", fee_pkr=100)
    with pytest.raises(dlv.DeliveryError, match="already has an area"):
        dlv.save_zone(db, branch="PECHS", area="Khadda Market", fee_pkr=100)
    changed = dlv.save_zone(db, branch="PECHS", area="Khadda Market", fee_pkr=200, eta_minutes=45,
                            zone_id=z["zone_id"], by="Asif")
    assert changed["fee_pkr"] == 200 and dlv.quote(db, address="near khadda")["usual_fee_pkr"] == 200
    csv_text = ("Branch,Area,Fee,Minimum order,Free above,Minutes,Other spellings,Active\n"
                "Gulshan,Gulshan-e-Iqbal,120,800,3000,30,\"gulshan e iqbal, gulshan iqbal, gulshan\",yes\n"
                "Lahore,Model Town,100,,,30,,yes\n"
                "PECHS,Garden,abc,,,30,,yes\n")
    result = dlv.import_csv(db, csv_text, by="Asif")
    assert result["saved"] == 1 and len(result["problems"]) == 2 and "Unknown branch" in result["problems"][0]
    assert dlv.quote(db, area="gulshan", subtotal=2600)["fee_pkr"] == 120            # free only from 3,000 now
    assert "Khadda Market" in dlv.export_csv(db, PECHS) and "Gulshan" not in dlv.export_csv(db, PECHS)
    dlv.delete_zone(db, z["zone_id"], by="Asif")
    assert db["activity_log"].count_documents({"action": {"$regex": "^delivery."}}) >= 3


# ------------------------------------------------------------------ the cart moves to the branch that delivers
def test_the_cart_moves_with_the_new_branchs_prices(db):
    db["menu_items"].update_one({"_id": "MENU001", "branches.branch_id": GULSHAN}, {"$set": {"branches.$.price_pkr": 440}})
    cart = Cart(Catalog(db))
    cart.set_branch("PECHS")
    cart.add_item("MENU001", 2)
    with pytest.raises(CartError, match="Clear the cart first"):
        cart.set_branch("Gulshan")
    branch, notices = cart.move_to_branch("Gulshan")
    assert branch["_id"] == GULSHAN and notices == [] and cart.subtotal() == 880
    db["menu_items"].update_one({"_id": "MENU001", "branches.branch_id": PECHS},
                                {"$set": {"branches.$.enabled_for_order": "No"}})
    cart.catalog.invalidate()
    _, notices = cart.move_to_branch("PECHS")
    assert cart.lines == [] and "Chicken Biryani was removed" in notices[0]


def test_the_chat_tool_checks_the_area_and_picks_the_branch(db):
    tb = ToolBox(db, now_fn=now)
    listed = tb.call("check_delivery", {})
    assert "NIPA (PKR 100, about 30 min)" in listed["areas_by_branch"]["Gulshan-e-Iqbal"]
    r = tb.call("check_delivery", {"area": "Gulshan block 13"})
    assert r["delivered_from"] == "Gulshan-e-Iqbal" and tb.cart.branch_id == GULSHAN and "Branch set" in r["branch"]
    tb.cart.set_branch("PECHS")
    tb.cart.add_item("MENU001", 2)
    r = tb.call("check_delivery", {"area": "nipa"})
    assert "move the cart to Gulshan-e-Iqbal" in r["branch_switch_needed"] and tb.cart.branch_id == PECHS
    assert r["fee_for_this_cart_pkr"] == 100 and r["more_for_free_delivery_pkr"] == 1660
    moved = tb.call("set_branch", {"branch": "Gulshan-e-Iqbal", "move_cart": True})
    assert moved["branch"] == "Gulshan-e-Iqbal" and moved["cart"]["subtotal_pkr"] == 840
    review = tb.call("review_order", {"order_type": "delivery", "customer_name": "Ali", "phone": "03001234567",
                                      "address": "House 7, Street 2, near the park", "area": "NIPA"})["review"]
    assert review["delivery_area"] == "NIPA" and review["delivery_fee_pkr"] == 100 and review["total_pkr"] == 940
    assert "don't deliver" in tb.call("check_delivery", {"area": "Hyderabad"})["error"]


def test_without_areas_the_tool_says_the_restaurant_confirms(db):
    db["delivery_zones"].delete_many({})
    assert "confirms the delivery charge" in ToolBox(db, now_fn=now).call("check_delivery", {"area": "x"})["message"]


# ------------------------------------------------------------------ the app API
def test_the_app_gets_the_areas_and_can_move_the_cart(api):
    areas = api.get("/chat/delivery/areas").json()
    assert areas["enabled"] is True and areas["free_above_pkr"] == 2500
    nipa = next(a for a in areas["areas"] if a["area"] == "NIPA")
    assert nipa["branch_name"] == "Gulshan-e-Iqbal" and nipa["fee_pkr"] == 100
    assert config.DELIVERY_FREE_ABOVE_PKR == api.get("/chat/settings").json()["delivery_free_above_pkr"]

    sid, _ = chat_with_biryani(api)
    body = {**PICKUP, "order_type": "delivery", "address": "House 7, Street 2, near the park", "area": nipa["zone_id"]}
    wrong = api.post(f"/chat/{sid}/checkout/review", json=body)
    assert wrong.status_code == 422 and "delivered from our Gulshan-e-Iqbal branch" in wrong.json()["detail"]
    assert api.post(f"/chat/{sid}/cart/branch", json={"branch": "Gulshan-e-Iqbal"}).status_code == 422
    moved = api.post(f"/chat/{sid}/cart/branch", json={"branch": "Gulshan-e-Iqbal", "move": True}).json()
    assert moved["cart"]["branch"]["id"] == GULSHAN and moved["cart"]["items_count"] == 2
    review = api.post(f"/chat/{sid}/checkout/review", json=body).json()
    assert review["review"]["delivery_area"] == "NIPA" and review["review"]["total_pkr"] == 940
    placed = api.post(f"/chat/{sid}/checkout/place", json={"token": review["token"]}).json()["order"]
    assert placed["delivery_area"] == "NIPA" and placed["delivery_fee_pkr"] == 100


def test_a_saved_address_remembers_its_area(api, db):
    headers = register(api)
    sid, _ = chat_with_biryani(api, headers, qty=3)                     # 1,260: Karsaz needs 1,000
    body = {"order_type": "delivery", "address": "House 14, Street 3, near the bridge", "area": "Karsaz"}
    review = api.post(f"/chat/{sid}/checkout/review", json=body, headers=headers).json()
    api.post(f"/chat/{sid}/checkout/place", json={"token": review["token"]}, headers=headers)
    saved = api.get("/customer/me", headers=headers).json()["addresses"][0]
    assert saved["area"] == "Karsaz"
    sid2, _ = chat_with_biryani(api, headers, qty=3)
    again = api.post(f"/chat/{sid2}/checkout/review", json={"order_type": "delivery", "address_id": saved["id"]},
                     headers=headers).json()
    assert again["review"]["delivery_area"] == "Karsaz" and again["review"]["delivery_fee_pkr"] == 150


# ------------------------------------------------------------------ the staff screen
def test_the_delivery_areas_screen(monkeypatch, db):
    from tests.staffkit import open_staff_app
    at = open_staff_app(monkeypatch, db, username="asif", name="Asif", role="manager")
    assert "Delivery areas" in at.sidebar.radio(key="view").options
    at.sidebar.radio(key="view").set_value("Delivery areas").run()
    assert not at.exception and "SAMPLE areas" in at.info[0].value
    prefix = f"zone_{PECHS.replace('-', '_')}_pechs"
    at.number_input(key=f"{prefix}_fee").set_value(120)
    at.button(key=f"{prefix}_save").click().run()
    assert not at.exception and "PECHS saved: fee PKR 120" in at.success[0].value
    assert dlv.find_zone(db, "pechs")["fee_pkr"] == 120 and dlv.find_zone(db, "pechs")["sample"] is False
    at.button(key=f"{prefix}_pause").click().run()
    assert dlv.find_zone(db, "pechs")["active"] is False
    at.text_input(key="zone_new_area").set_value("Khadda Market")
    at.text_input(key="zone_new_aliases").set_value("khadda")
    at.button(key="zone_add").click().run()
    assert not at.exception and dlv.find_zone(db, "khadda")["branch_id"] == PECHS
    cashier = open_staff_app(monkeypatch, db, username="sana", name="Sana", role="cashier")
    assert "Delivery areas" not in cashier.sidebar.radio(key="view").options
