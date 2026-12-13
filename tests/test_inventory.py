"""Phase 5: stock, wastage, corrections, deliveries, purchase orders, stock counts, reports, the API and the screens."""
import copy
from datetime import datetime

import pytest

from app import inventory as inv
from app import orders as svc
from app import reports as rpt
from app import staff as stf
from app.ingest import ingest
from app.money import ApprovalError
from chatbot.clock import PKT
from tests.staffkit import PIN, make_user, open_staff_app

PECHS = "UTG-KHI-001"
T0 = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)


def now():
    return T0


def row(db, ing, branch=PECHS):
    return db.branch_stock.find_one({"_id": f"{branch}:{ing}"})


@pytest.fixture()
def team(db):
    return {"manager": make_user(db, "asif", "Asif Ali", "manager"), "kitchen": make_user(db, "imran", "Imran Chef", "kitchen"),
            "cashier": make_user(db, "sana", "Sana Khan", "cashier"), "waiter": make_user(db, "ali", "Ali Raza", "waiter")}


# ------------------------------------------------------------------ reading stock
def test_stock_view_follows_the_data_and_the_rules(db):
    view = inv.stock_view(db, PECHS)
    assert view["totals"]["items"] == 60 and view["totals"]["reorder"] == 2 and view["totals"]["out"] == 0
    first = view["rows"][0]
    assert first["status"] == inv.REORDER                                  # low items come first
    mutton = next(r for r in view["rows"] if r["ingredient_id"] == "ING004")
    assert mutton["available"] == 3.44 and mutton["suggested_buy"] == 26.4        # target 30 - on hand 3.62, in 0.1 steps
    cans = next(r for r in view["rows"] if r["ingredient_id"] == "ING052")
    assert cans["unit"] == "pcs" and cans["suggested_buy"] == 346                  # pieces: whole numbers
    assert inv.status_of(0, 5) == inv.OUT and inv.status_of(5, 5) == inv.REORDER and inv.status_of(6, 5) == inv.OK
    assert [r["name"] for r in inv.stock_view(db, PECHS, search="mutton")["rows"]] == ["Mutton"]
    assert {r["category"] for r in inv.stock_view(db, PECHS, category="Meat")["rows"]} == {"Meat"}


# ------------------------------------------------------------------ wastage and corrections
def test_wastage_lowers_stock_and_leaves_a_movement(db):
    before = row(db, "ING001")
    m = inv.record_wastage(db, branch="PECHS", ingredient_id="ing001", quantity=1.5, reason="Spoiled", by="Imran", now_fn=now)
    after = row(db, "ING001")
    assert round(after["on_hand"] - before["on_hand"], 3) == -1.5 and round(after["available"] - before["available"], 3) == -1.5
    assert round(after["wastage"] - before["wastage"], 3) == 1.5
    assert m["movement_id"] == "MOV-2026-000001" and m["movement_type"] == "WASTAGE" and m["value_pkr"] == -1650
    assert m["unit"] == "kg" and m["by"] == "Imran"
    assert db.activity_log.find_one({"action": "inventory.wastage"})["ref"] == "MOV-2026-000001"


@pytest.mark.parametrize("kwargs, message", [
    ({"quantity": 0}, "more than 0"),
    ({"quantity": "lots"}, "not a number"),
    ({"reason": "Ate it"}, "Choose a reason"),
    ({"reason": "Other"}, "Say what happened"),
    ({"ingredient_id": "ING999"}, "not stocked"),
    ({"branch": "Clifton"}, "Unknown branch"),
])
def test_wastage_is_checked(db, kwargs, message):
    details = {"branch": "PECHS", "ingredient_id": "ING001", "quantity": 1, "reason": "Spoiled", **kwargs}
    with pytest.raises(inv.InventoryError, match=message):
        inv.record_wastage(db, **details)


def test_stock_held_for_orders_cannot_be_wasted(db):
    order = svc.create_order(db, branch="PECHS", order_type="pickup", customer_name="Ali", phone="03001234567",
                             items=[{"menu_id": "MENU004", "quantity": 2}], now_fn=now)       # Mutton Karahi holds mutton
    held = row(db, "ING004")["reserved"]
    assert held > 0 and order["status"] == "PENDING"
    free = row(db, "ING004")["available"]
    with pytest.raises(inv.InventoryError, match="is held for open orders") as exc:
        inv.record_wastage(db, branch="PECHS", ingredient_id="ING004", quantity=free + 0.1, reason="Spoiled")
    assert exc.value.status == 409
    assert inv.record_wastage(db, branch="PECHS", ingredient_id="ING004", quantity=free, reason="Spoiled",
                              approved_by="Asif")["qty_signed"] == -free


def test_big_wastage_needs_a_manager(db, team):
    with pytest.raises(inv.InventoryError, match="more than 2,000") as exc:              # 5 kg x 1100 = 5,500
        inv.record_wastage(db, branch="PECHS", ingredient_id="ING001", quantity=5, reason="Expired")
    assert exc.value.status == 403
    with pytest.raises(inv.InventoryError, match="manager's approval"):                   # a typed name is not enough
        inv.record_wastage(db, branch="PECHS", ingredient_id="ING001", quantity=5, reason="Expired", approved_by="Asif")
    ok = inv.record_wastage(db, branch="PECHS", ingredient_id="ING001", quantity=5, reason="Expired", by="Imran Chef",
                            approved_by=stf.approve(db, "inventory.approve", user=team["kitchen"], username="asif", pin=PIN))
    assert ok["approved_by"] == "Asif Ali"
    small = inv.record_wastage(db, branch="PECHS", ingredient_id="ING001", quantity=1, reason="Dropped or spilled")
    assert small["approved_by"] is None                                                   # 1,100: no approval needed


def test_corrections_go_both_ways(db):
    before = row(db, "ING010")["on_hand"]
    up = inv.adjust_stock(db, branch="PECHS", ingredient_id="ING010", change=4, reason="Found extra stock", now_fn=now)
    down = inv.adjust_stock(db, branch="PECHS", ingredient_id="ING010", change=-1, reason="Entry mistake", now_fn=now)
    assert up["movement_type"] == "ADJUSTMENT" and up["qty_signed"] == 4 and down["qty_signed"] == -1
    assert round(row(db, "ING010")["on_hand"] - before, 3) == 3
    with pytest.raises(inv.InventoryError, match="cannot be 0"):
        inv.adjust_stock(db, branch="PECHS", ingredient_id="ING010", change=0, reason="Entry mistake")


# ------------------------------------------------------------------ deliveries
def test_delivery_adds_stock_and_averages_the_cost(db):
    before = row(db, "ING004")                                                           # mutton: 3.62 kg at 2600
    d = inv.receive_delivery(db, branch="PECHS", supplier_id="SUP01", by="Imran", now_fn=now,
                             lines=[{"ingredient_id": "ING004", "qty": 10, "unit_cost": 2800},
                                    {"ingredient_id": "ING001", "qty": 5}])               # no price: today's price
    assert d["delivery_no"] == "GRN-2026-000001" and d["supplier_name"] == "Karachi Protein Supply"
    assert d["total_value"] == 10 * 2800 + 5 * 1100
    after = row(db, "ING004")
    assert round(after["on_hand"] - before["on_hand"], 3) == 10 and round(after["received"] - before["received"], 3) == 10
    assert after["unit_cost_pkr"] == round((3.62 * 2600 + 10 * 2800) / 13.62, 2)            # weighted average
    moves = list(db.stock_movements.find({"reference": "GRN-2026-000001"}))
    assert len(moves) == 2 and {m["movement_type"] for m in moves} == {"RECEIPT"}
    assert after["stock_status"] == inv.OK                                                # no longer low
    with pytest.raises(inv.InventoryError, match="listed twice"):
        inv.receive_delivery(db, branch="PECHS", lines=[{"ingredient_id": "ING001", "qty": 1}, {"ingredient_id": "ING001", "qty": 1}])
    with pytest.raises(inv.InventoryError, match="Unknown supplier"):
        inv.receive_delivery(db, branch="PECHS", supplier_id="SUP99", lines=[{"ingredient_id": "ING001", "qty": 1}])


def test_completed_orders_record_their_cost_and_keep_status_in_step(db):
    o = svc.create_order(db, branch="PECHS", order_type="pickup", customer_name="Ali", phone="03001234567",
                         items=[{"menu_id": "MENU001", "quantity": 1}], now_fn=now)
    for status in ("CONFIRMED", "READY", "COMPLETED"):
        svc.change_status(db, o["order_no"], status, now_fn=now)
    m = db.stock_movements.find_one({"reference": o["order_no"]})
    assert m["movement_type"] == "ORDER_CONSUMPTION" and m["unit_cost_pkr"] > 0 and m["value_pkr"] < 0


def test_dishes_follow_stock_for_staff_and_the_chatbot(db):
    from chatbot.tools import ToolBox
    free = row(db, "ING004")["available"]
    inv.adjust_stock(db, branch="PECHS", ingredient_id="ING004", change=-free, reason="Stock missing", approved_by="Asif")
    dishes = {d["dish"]: d for d in inv.affected_dishes(db, PECHS)}
    assert dishes["Mutton Karahi"]["status"] == "SOLD OUT" and dishes["Mutton Karahi"]["because_of"] == "Mutton"
    answer = ToolBox(db).call("check_availability", {"menu_id": "MENU004", "branch": "PECHS"})
    assert answer["branches"][0]["status"] == "OUT_OF_STOCK"


# ------------------------------------------------------------------ purchase orders
def test_purchase_order_full_cycle(db, team):
    groups = inv.suggestions(db, PECHS)
    assert {g["supplier_id"] for g in groups} == {"SUP01", "SUP07"}                      # mutton + soft drinks are low
    made = inv.create_pos_from_suggestions(db, branch="PECHS", by="Asif Ali", now_fn=now)
    assert [p["status"] for p in made] == ["DRAFT", "DRAFT"] and inv.suggestions(db, PECHS) == []   # nothing twice
    mutton_po = next(p for p in made if p["supplier_id"] == "SUP01")
    no = mutton_po["po_no"]
    edited = inv.update_po_lines(db, no, lines=[{"ingredient_id": "ING004", "qty": 20, "unit_cost": 2600}], by="Asif Ali")
    assert edited["total"] == 52000
    with pytest.raises(inv.InventoryError, match="manager's approval"):
        inv.approve_po(db, no, approved_by="Asif")                                       # a typed name is not enough
    po = inv.approve_po(db, no, approved_by=stf.approve(db, "purchasing.approve", user=team["manager"]), by="Asif Ali")
    assert po["status"] == "APPROVED" and po["approved_by"] == "Asif Ali"
    with pytest.raises(inv.InventoryError, match="only drafts"):
        inv.update_po_lines(db, no, lines=[{"ingredient_id": "ING004", "qty": 1}])
    assert "PO-2026-" in inv.po_text(po) and "Mutton" in inv.po_text(po)
    inv.send_po(db, no, by="Asif Ali")
    first = inv.receive_po(db, no, lines=[{"ingredient_id": "ING004", "qty": 12}], by="Imran Chef", now_fn=now)
    assert first["po"]["status"] == "PARTIAL" and first["po"]["outstanding"][0]["qty"] == 8
    assert first["delivery"]["po_no"] == no
    with pytest.raises(inv.InventoryError, match="Not on"):
        inv.receive_po(db, no, lines=[{"ingredient_id": "ING001", "qty": 1}])
    second = inv.receive_po(db, no, lines=[{"ingredient_id": "ING004", "qty": 8}], by="Imran Chef", now_fn=now)
    assert second["po"]["status"] == "RECEIVED" and second["po"]["outstanding"] == []
    assert len(db.purchase_orders.find_one({"_id": no})["deliveries"]) == 2
    with pytest.raises(inv.InventoryError, match="nothing can be received"):
        inv.receive_po(db, no, lines=[{"ingredient_id": "ING004", "qty": 1}])


def test_purchase_orders_can_be_cancelled_or_closed(db):
    draft = inv.create_po(db, branch="PECHS", supplier_id="SUP01", lines=[{"ingredient_id": "ING001", "qty": 10}])
    assert inv.close_po(db, draft["po_no"], reason="Ordered by phone instead")["status"] == "CANCELLED"
    po = inv.create_po(db, branch="PECHS", supplier_id="SUP01", lines=[{"ingredient_id": "ING001", "qty": 10}])
    inv.approve_po(db, po["po_no"], approved_by="Asif")                                  # no accounts yet: typed name
    inv.receive_po(db, po["po_no"], lines=[{"ingredient_id": "ING001", "qty": 4}])
    closed = inv.close_po(db, po["po_no"], reason="Supplier ran out")
    assert closed["status"] == "CLOSED" and closed["closed_reason"] == "Supplier ran out"
    with pytest.raises(inv.InventoryError, match="reason"):
        inv.close_po(db, inv.create_po(db, branch="PECHS", supplier_id="SUP01",
                                       lines=[{"ingredient_id": "ING001", "qty": 1}])["po_no"], reason="")


def test_two_people_cannot_book_the_same_delivery_twice(db):
    po = inv.create_po(db, branch="PECHS", supplier_id="SUP01", lines=[{"ingredient_id": "ING001", "qty": 10}])
    inv.approve_po(db, po["po_no"], approved_by="Asif")
    stale = db.purchase_orders.find_one({"_id": po["po_no"]})
    inv.receive_po(db, po["po_no"], lines=[{"ingredient_id": "ING001", "qty": 10}])
    with pytest.raises(inv.InventoryError, match="changed by someone else"):
        inv._save_po(db, stale, {"status": "RECEIVED"}, {"status": "RECEIVED", "at": "", "by": "x", "note": None},
                     T0, ["APPROVED"])


# ------------------------------------------------------------------ stock counts
def test_blind_stock_count_then_manager_approves(db, team):
    count = inv.start_count(db, branch="PECHS", category="Meat", by="Imran Chef", now_fn=now)
    no = count["count_no"]
    assert no == "COUNT-2026-000001" and len(count["lines"]) == 6
    assert "expected" not in str(count) and "on_hand" not in str(count)                  # blind
    with pytest.raises(inv.InventoryError, match="already open"):
        inv.start_count(db, branch="PECHS")
    with pytest.raises(inv.InventoryError, match="Nothing has been counted"):
        inv.finish_count(db, no, approved_by=stf.approve(db, "inventory.approve", user=team["manager"]))
    beef = row(db, "ING003")["on_hand"]
    inv.enter_counts(db, no, {"ING003": 10, "ING001": None}, by="Imran Chef")
    inv.enter_counts(db, no, {"ING004": 3.62}, by="Imran Chef")                          # same as expected
    review = inv.review_count(db, no)
    assert review["counted"] == 2 and review["differences"] == 1
    assert review["rows"][0]["difference"] == round(10 - beef, 3)
    with pytest.raises(ApprovalError, match="not allowed"):                               # a cashier's PIN is not enough
        stf.approve(db, "inventory.approve", user=team["kitchen"], username="sana", pin=PIN)
    done = inv.finish_count(db, no, approved_by=stf.approve(db, "inventory.approve", user=team["manager"]), by="Asif Ali")
    assert done["status"] == "FINISHED" and done["approved_by"] == "Asif Ali"
    assert row(db, "ING003")["on_hand"] == pytest.approx(10)
    assert db.stock_movements.find_one({"reference": no, "ingredient_id": "ING003"})["movement_type"] == "COUNT_ADJUSTMENT"
    assert db.stock_movements.count_documents({"reference": no}) == 1                     # only real differences
    assert inv.start_count(db, branch="PECHS")["count_no"] == "COUNT-2026-000002"         # the lock is gone


def test_counts_can_be_cancelled_and_are_checked(db):
    c = inv.start_count(db, branch="PECHS", category="Beverages")
    with pytest.raises(inv.InventoryError, match="Not part of this count"):
        inv.enter_counts(db, c["count_no"], {"ING001": 5})
    with pytest.raises(inv.InventoryError, match="cannot be negative"):
        inv.enter_counts(db, c["count_no"], {c["lines"][0]["ingredient_id"]: -1})
    inv.cancel_count(db, c["count_no"])
    assert inv.open_count(db, PECHS) is None
    with pytest.raises(inv.InventoryError, match="No ingredients in category"):
        inv.start_count(db, branch="PECHS", category="Nope")


# ------------------------------------------------------------------ the data load keeps live stock
def test_reloading_the_json_keeps_live_stock(db, workbooks):
    inv.record_wastage(db, branch="PECHS", ingredient_id="ING001", quantity=1, reason="Spoiled")
    live = row(db, "ING001")["on_hand"]
    menu, stock_file = copy.deepcopy(workbooks[0]), workbooks[1]
    menu["Menu_Items"][0]["Base_Price_PKR"] = 777
    stats = ingest(db, menu, stock_file, prune=True)
    assert stats["collections"]["menu_items"]["updated"] == 1                            # the menu side still updates
    assert stats["collections"]["branch_stock"]["updated"] == 0 and row(db, "ING001")["on_hand"] == live
    assert db.stock_movements.count_documents({"movement_type": "WASTAGE", "data_type": "LIVE"}) == 1   # not pruned
    ingest(db, menu, stock_file, reset_stock=True)                                       # asked for explicitly
    assert row(db, "ING001")["on_hand"] != live and db.stock_movements.count_documents({"data_type": "LIVE"}) == 0


# ------------------------------------------------------------------ roles after the upgrade
def test_existing_roles_get_the_new_permissions_once(db):
    stf.ensure_roles(db)
    db.staff_roles.update_one({"_id": "kitchen"}, {"$set": {"permissions": ["orders.view", "kitchen.update"]},
                                                   "$unset": {"known": ""}})               # a Phase 4 database
    stf.ensure_roles(db)
    kitchen = stf.role_permissions(db, "kitchen")
    assert "inventory.waste" in kitchen and "orders.cancel" not in kitchen               # admin's old choice kept
    stf.set_role_permissions(db, "kitchen", ["kitchen.update"])                          # admin removes inventory
    stf.ensure_roles(db)
    assert stf.role_permissions(db, "kitchen") == ["kitchen.update"]                     # never handed back
    assert "purchasing.approve" in stf.role_permissions(db, "manager")


# ------------------------------------------------------------------ reports
def test_inventory_reports(db):
    f = dict(branch_id=PECHS, date_from="2026-11-17", date_to="2026-11-17", now_fn=now)
    inv.record_wastage(db, branch="PECHS", ingredient_id="ING001", quantity=1, reason="Spoiled", now_fn=now)
    inv.adjust_stock(db, branch="PECHS", ingredient_id="ING001", change=2, reason="Found extra stock", approved_by="Asif",
                     now_fn=now)
    inv.receive_delivery(db, branch="PECHS", supplier_id="SUP01", lines=[{"ingredient_id": "ING001", "qty": 10}], now_fn=now)
    w = rpt.wastage(db, **f)
    assert w["totals"] == {"wastage_value": 1100, "wastage_entries": 1, "corrections_value": 2200}
    assert w["by_reason"] == [{"reason": "Spoiled", "value": 1100}]
    p = rpt.purchases(db, **f)
    assert p["totals"]["value"] == 11000 and p["by_supplier"][0]["supplier"] == "Karachi Protein Supply"
    s = rpt.stock(db, branch_id=PECHS, now_fn=now)
    assert s["totals"]["items"] == 60 and s["totals"]["value"] == inv.stock_view(db, PECHS)["totals"]["value"]
    fc = rpt.food_cost(db, branch_id=PECHS, now_fn=now)
    biryani = next(r for r in fc["rows"] if r["dish"] == "Chicken Biryani")
    assert biryani["price"] == 420 and 0 < biryani["food_cost_percent"] < 100
    o = svc.create_order(db, branch="PECHS", order_type="pickup", customer_name="Ali", phone="03001234567",
                         items=[{"menu_id": "MENU001", "quantity": 2}], now_fn=now)
    for status in ("CONFIRMED", "READY", "COMPLETED"):
        svc.change_status(db, o["order_no"], status, now_fn=now)
    u = rpt.usage(db, **f)
    assert u["rows"] and u["totals"]["cost_of_sales"] > 0


# ------------------------------------------------------------------ the API
def login(client, username):
    r = client.post("/auth/login", json={"username": username, "pin": PIN})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_inventory_api_permissions(client, db, team):
    kitchen, cashier, manager, waiter = (login(client, u) for u in ("imran", "sana", "asif", "ali"))
    assert client.get(f"/inventory/{PECHS}", headers=cashier).status_code == 403
    assert client.get(f"/inventory/{PECHS}", headers=kitchen).json()["totals"]["items"] == 60
    r = client.post(f"/inventory/{PECHS}/wastage", headers=kitchen, json={"ingredient_id": "ING001", "qty": 1, "reason": "Spoiled"})
    assert r.status_code == 201 and r.json()["by"] == "Imran Chef"
    big = {"ingredient_id": "ING001", "qty": 5, "reason": "Expired"}
    assert client.post(f"/inventory/{PECHS}/wastage", headers=kitchen, json=big).status_code == 403
    r = client.post(f"/inventory/{PECHS}/wastage", headers=kitchen, json={**big, "approver_username": "asif", "approver_pin": PIN})
    assert r.status_code == 201 and r.json()["approved_by"] == "Asif Ali"
    r = client.post(f"/inventory/{PECHS}/deliveries", headers=kitchen,
                    json={"supplier_id": "SUP01", "lines": [{"ingredient_id": "ING004", "qty": 10}]})
    assert r.status_code == 201 and r.json()["delivery_no"].startswith("GRN-")
    # purchase orders: the kitchen receives but does not buy
    assert client.post("/purchase-orders/from-suggestions", headers=kitchen, json={"branch": "PECHS"}).status_code == 403
    made = client.post("/purchase-orders/from-suggestions", headers=manager, json={"branch": "PECHS"}).json()
    no = made[0]["po_no"]
    assert client.post(f"/purchase-orders/{no}/approve", headers=manager, json={}).json()["status"] == "APPROVED"
    assert client.get(f"/purchase-orders/{no}/text", headers=kitchen).text.startswith(" ")
    line = made[0]["lines"][0]
    r = client.post(f"/purchase-orders/{no}/receive", headers=kitchen, json={"lines": [{"ingredient_id": line["ingredient_id"],
                                                                                         "qty": line["qty"]}]})
    assert r.status_code == 200 and r.json()["po"]["status"] == "RECEIVED"
    # stock counts are blind for the kitchen, not for the manager
    c = client.post("/stock-counts", headers=kitchen, json={"branch": "PECHS", "category": "Meat"}).json()
    client.put(f"/stock-counts/{c['count_no']}/lines", headers=kitchen, json={"counts": {"ING003": 10}})
    assert "review" not in client.get(f"/stock-counts/{c['count_no']}", headers=kitchen).json()
    assert client.get(f"/stock-counts/{c['count_no']}", headers=manager).json()["review"]["counted"] == 1
    assert client.post(f"/stock-counts/{c['count_no']}/finish", headers=kitchen, json={}).status_code == 403
    assert client.post(f"/stock-counts/{c['count_no']}/finish", headers=manager, json={}).json()["status"] == "FINISHED"
    # the old data API: logins, catalog.edit, and stock is read-only there
    assert client.get("/menu-items/MENU001").status_code == 401
    assert client.get("/menu-items/MENU001", headers=waiter).status_code == 200
    assert client.patch("/menu-items/MENU001", headers=waiter, json={"base_price_pkr": 1}).status_code == 403
    assert client.patch("/menu-items/MENU001", headers=manager, json={"base_price_pkr": 430}).status_code == 200
    assert client.patch(f"/branch-stock/{PECHS}:ING001", headers=manager, json={"available": 99}).status_code == 405
    assert client.post("/admin/reindex", headers=waiter).status_code == 403
    assert client.get(f"/inventory/{PECHS}/movements", headers=manager, params={"ingredient_id": "ING001"}).json()


# ------------------------------------------------------------------ the staff screens
def test_kitchen_records_wastage_on_the_stock_screen(monkeypatch, db, team):
    at = open_staff_app(monkeypatch, db, username="imran", role="kitchen")
    assert at.sidebar.radio(key="view").options == ["Kitchen", "Kitchen display", "Today", "Stock", "Purchasing", "Stock count"]
    at.sidebar.radio(key="view").set_value("Stock").run()
    assert not at.exception and {m.label for m in at.metric} >= {"Stock value (PKR)", "Low: reorder"}
    at.selectbox(key="iw_ing").set_value("ING001")
    at.number_input(key="iw_qty").set_value(5.0)
    at.selectbox(key="iw_reason").set_value("Expired").run()
    at.button(key="iw_go").click().run()
    assert any("more than 2,000" in e.value for e in at.error)                           # needs a manager
    at.text_input(key="iw_mgr").set_value("asif")
    at.text_input(key="iw_pin").set_value(PIN).run()
    at.button(key="iw_go").click().run()
    moved = db.stock_movements.find_one({"movement_type": "WASTAGE", "data_type": "LIVE"})
    assert moved["approved_by"] == "Asif Ali" and moved["by"] == "Imran Chef" and not at.exception


def test_manager_orders_and_kitchen_receives_on_screen(monkeypatch, db, team):
    at = open_staff_app(monkeypatch, db, username="asif", role="manager")
    at.sidebar.radio(key="view").set_value("Purchasing").run()
    at.button(key="po_auto").click().run()
    pos = list(db.purchase_orders.find().sort("_id"))
    assert len(pos) == 2 and not at.exception
    no = pos[0]["_id"]
    at.button(key=f"{no}_approve").click().run()
    assert db.purchase_orders.find_one({"_id": no})["status"] == "APPROVED"
    kitchen = open_staff_app(monkeypatch, db, username="imran", role="kitchen")
    kitchen.sidebar.radio(key="view").set_value("Purchasing").run()
    assert not [b for b in kitchen.button if b.key == "po_auto"]                         # the kitchen does not buy
    kitchen.button(key=f"{no}_recv").click().run()
    assert db.purchase_orders.find_one({"_id": no})["status"] == "RECEIVED" and db.deliveries.count_documents({}) == 1


def test_count_screen_is_blind_for_the_kitchen(monkeypatch, db, team):
    kitchen = open_staff_app(monkeypatch, db, username="imran", role="kitchen")
    kitchen.sidebar.radio(key="view").set_value("Stock count").run()
    kitchen.selectbox(key="sc_cat").set_value("Meat").run()
    kitchen.button(key="sc_start").click().run()
    no = db.stock_counts.find_one()["_id"]
    kitchen.number_input(key=f"{no}_ING003").set_value(10.0).run()
    kitchen.button(key=f"{no}_save").click().run()
    assert not [s for s in kitchen.subheader if "Manager review" in s.value]                # no expected numbers shown
    manager = open_staff_app(monkeypatch, db, username="asif", role="manager")
    manager.sidebar.radio(key="view").set_value("Stock count").run()
    assert any("Manager review" in s.value for s in manager.subheader)
    manager.button(key=f"{no}_finish").click().run()
    assert db.stock_counts.find_one({"_id": no})["status"] == "FINISHED" and row(db, "ING003")["on_hand"] == pytest.approx(10)


def test_inventory_reports_on_screen(monkeypatch, db, team):
    at = open_staff_app(monkeypatch, db, username="asif", role="manager")
    at.sidebar.radio(key="view").set_value("Reports").run()
    for name in ("stock", "wastage", "purchases", "usage", "food_cost"):
        at.radio(key="rep_name").set_value(name).run()
        assert not at.exception, name
