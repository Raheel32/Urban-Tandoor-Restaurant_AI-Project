"""Real orders: rules, stock reservation, numbering, statuses (app/orders.py) and the /orders API. In-memory MongoDB, real data."""
from datetime import datetime

import pytest

from app import config
from app import orders as svc
from chatbot.clock import PKT

PECHS = "UTG-KHI-001"
NOON = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)


def now():
    return NOON


def place(db, **changes):
    details = dict(branch="PECHS", order_type="pickup", customer_name="Ali Khan", phone="0300 1234567",
                   items=[{"menu_id": "MENU001", "quantity": 2}])
    details.update(changes)
    return svc.create_order(db, now_fn=now, **details)


def stock(db, ingredient, branch=PECHS):
    return db.branch_stock.find_one({"_id": f"{branch}:{ingredient}"})


def snapshot(db, order):
    return {r["ingredient_id"]: dict(stock(db, r["ingredient_id"], order["branch_id"])) for r in order["reserved_stock"]}


# ------------------------------------------------------------------ placing
def test_pickup_order_is_priced_from_the_database_numbered_and_reserves_stock(db):
    before = {s["ingredient_id"]: s for s in db.branch_stock.find({"branch_id": PECHS})}
    order = place(db)
    assert order["order_no"] == "ORD-2026-000001" and order["status"] == svc.PENDING
    assert order["total_pkr"] == 840 and order["subtotal_pkr"] == 840 and order["lines"][0]["unit_price_pkr"] == 420
    assert order["customer"] == {"name": "Ali Khan", "phone": "+923001234567"}
    assert order["business_date"] == "2026-11-17" and order["payment"]["method"] == "Pay at the counter"
    assert "session_id" not in order and "client_key" not in order and "_id" not in order
    assert order["reserved_stock"] and order["stock_state"] == "reserved"
    for r in order["reserved_stock"]:
        after = stock(db, r["ingredient_id"])
        old = before[r["ingredient_id"]]
        assert after["available"] == pytest.approx(old["available"] - r["qty"])
        assert after["reserved"] == pytest.approx(old["reserved"] + r["qty"])


def test_order_numbers_increase_and_repair_themselves_after_a_counter_reset(db):
    assert place(db)["order_no"] == "ORD-2026-000001"
    assert place(db)["order_no"] == "ORD-2026-000002"
    db.counters.delete_many({})                                    # someone reset the counter, old orders remain
    assert place(db)["order_no"] == "ORD-2026-000003"              # no reuse of 000001
    assert db.orders.count_documents({}) == 3


def test_same_client_key_returns_the_same_order_and_reserves_once(db):
    first = place(db, client_key="chat:abc")
    reserved_after_first = snapshot(db, first)
    second = place(db, client_key="chat:abc")
    assert second["order_no"] == first["order_no"] and db.orders.count_documents({}) == 1
    assert snapshot(db, first) == reserved_after_first


@pytest.mark.parametrize("changes, message", [
    ({"phone": None}, "mobile number is needed"),
    ({"phone": "12345"}, "does not look right"),
    ({"customer_name": "1"}, "name"),
    ({"order_type": "delivery", "address": "short"}, "full delivery address"),
    ({"order_type": "dine_in", "phone": None}, "table number"),
    ({"order_type": "dine_in", "table_no": 19}, "tables 1 to 18"),
    ({"order_type": "takeaway"}, "Order type must be one of"),
    ({"items": []}, "no items"),
    ({"branch": "Clifton"}, "Unknown branch"),
    ({"items": [{"menu_id": "MENU001", "quantity": 0}]}, "between 1 and 20"),
])
def test_bad_details_are_refused_with_a_clear_message(db, changes, message):
    with pytest.raises(svc.OrderError, match=message):
        place(db, **changes)
    assert db.orders.count_documents({}) == 0


def test_dine_in_and_delivery_details_are_stored(db):
    dine = place(db, order_type="dine_in", phone=None, table_no=7, note="Birthday table")
    assert dine["table_no"] == 7 and dine["customer"]["phone"] is None and dine["note"] == "Birthday table"
    deliver = place(db, order_type="delivery", address="House 12, Street 4, Block 6, PECHS, Karachi")
    assert deliver["delivery"]["address"].startswith("House 12") and deliver["payment"]["method"] == "Cash on delivery"


def test_draft_dishes_and_disabled_order_types_cannot_be_ordered(db, monkeypatch):
    draft = next(i for i in db.menu_items.find() if i.get("catalog_status", "").startswith("Draft"))
    with pytest.raises(svc.OrderError, match="not available for ordering"):
        place(db, items=[{"menu_id": draft["_id"]}])
    monkeypatch.setattr(config, "ORDER_TYPES", ("pickup", "dine_in"))
    with pytest.raises(svc.OrderError, match="Delivery orders are not available"):
        place(db, order_type="delivery", address="House 12, Street 4, Block 6, PECHS")


def test_delivery_fee_and_minimum_order(db, monkeypatch):
    db["delivery_zones"].delete_many({})                 # a branch without delivery areas: the .env settings decide
    unset = place(db, order_type="delivery", address="House 12, Street 4, Block 6, PECHS")
    assert unset["delivery_fee_pkr"] is None and unset["total_pkr"] == 840
    assert any("confirm it when they call" in n for n in unset["charges_note"])
    monkeypatch.setattr(config, "DELIVERY_FEE_PKR", 150.0)
    with_fee = place(db, order_type="delivery", address="House 12, Street 4, Block 6, PECHS")
    assert with_fee["delivery_fee_pkr"] == 150 and with_fee["total_pkr"] == 990
    monkeypatch.setattr(config, "MIN_DELIVERY_ORDER_PKR", 1000.0)
    with pytest.raises(svc.OrderError, match="minimum order of PKR 1000"):
        place(db, order_type="delivery", address="House 12, Street 4, Block 6, PECHS")
    assert place(db, order_type="pickup")["delivery_fee_pkr"] is None          # minimum applies to delivery only


def test_not_enough_stock_is_refused_and_nothing_is_reserved(db):
    first = place(db)
    ing = first["reserved_stock"][0]["ingredient_id"]
    db.branch_stock.update_one({"_id": f"{PECHS}:{ing}"}, {"$set": {"available": 0.0}})
    before = {s["_id"]: (s["available"], s["reserved"]) for s in db.branch_stock.find({"branch_id": PECHS})}
    with pytest.raises(svc.OrderError) as err:
        place(db)
    assert err.value.status == 409
    assert {s["_id"]: (s["available"], s["reserved"]) for s in db.branch_stock.find({"branch_id": PECHS})} == before


def test_reservation_is_all_or_nothing(db):
    from decimal import Decimal
    a, b = "ING001", "ING002"
    db.branch_stock.update_one({"_id": f"{PECHS}:{b}"}, {"$set": {"available": 0.1}})
    before_a = stock(db, a)["available"]
    with pytest.raises(svc.OrderError, match="ran out"):
        svc._reserve(db, PECHS, {a: Decimal("1"), b: Decimal("5")})          # a succeeds, b fails -> a is given back
    assert stock(db, a)["available"] == pytest.approx(before_a)


def test_auto_accept_setting(db, monkeypatch):
    monkeypatch.setattr(config, "ORDER_AUTO_ACCEPT", True)
    order = place(db)
    assert order["status"] == svc.CONFIRMED and [h["status"] for h in order["status_history"]] == ["PENDING", "CONFIRMED"]


# ------------------------------------------------------------------ statuses
def test_pickup_happy_path_consumes_stock_and_records_movements(db):
    order = place(db)
    reserved = snapshot(db, order)
    no = order["order_no"]
    for status in (svc.CONFIRMED, svc.READY, svc.COMPLETED):
        order = svc.change_status(db, no, status, by="Sana", now_fn=now)
    assert order["status"] == svc.COMPLETED and order["stock_state"] == "consumed"
    assert [h["status"] for h in order["status_history"]] == ["PENDING", "CONFIRMED", "READY", "COMPLETED"]
    assert order["status_history"][1]["by"] == "Sana"
    for r in order["reserved_stock"]:
        after, was = stock(db, r["ingredient_id"]), reserved[r["ingredient_id"]]
        assert after["reserved"] == pytest.approx(was["reserved"] - r["qty"])
        assert after["on_hand"] == pytest.approx(was["on_hand"] - r["qty"])
        assert after["available"] == pytest.approx(was["available"])            # already taken at placement
    moves = list(db.stock_movements.find({"reference": no}))
    assert len(moves) == len(order["reserved_stock"]) and all(m["movement_type"] == "ORDER_CONSUMPTION" for m in moves)


def test_delivery_must_go_out_before_completion_and_pickup_never_goes_out(db):
    d = place(db, order_type="delivery", address="House 12, Street 4, Block 6, PECHS")["order_no"]
    svc.change_status(db, d, svc.CONFIRMED)
    svc.change_status(db, d, svc.READY)
    with pytest.raises(svc.OrderError, match="must go out for delivery"):
        svc.change_status(db, d, svc.COMPLETED)
    svc.change_status(db, d, svc.OUT_FOR_DELIVERY)
    assert svc.change_status(db, d, svc.COMPLETED)["status"] == svc.COMPLETED
    p = place(db)["order_no"]
    svc.change_status(db, p, svc.CONFIRMED)
    svc.change_status(db, p, svc.READY)
    with pytest.raises(svc.OrderError, match="Only delivery orders"):
        svc.change_status(db, p, svc.OUT_FOR_DELIVERY)


def test_invalid_moves_final_states_and_kitchen_undo(db):
    no = place(db)["order_no"]
    with pytest.raises(svc.OrderError) as err:
        svc.change_status(db, no, svc.READY)                                    # must be accepted first
    assert err.value.status == 409
    with pytest.raises(svc.OrderError, match="Unknown status"):
        svc.change_status(db, no, "EATEN")
    svc.change_status(db, no, svc.CONFIRMED)
    svc.change_status(db, no, svc.READY)
    assert svc.change_status(db, no, svc.CONFIRMED)["status"] == svc.CONFIRMED   # undo: back to cooking
    svc.change_status(db, no, svc.READY)
    svc.change_status(db, no, svc.COMPLETED)
    with pytest.raises(svc.OrderError):
        svc.change_status(db, no, svc.CANCELLED, reason="too late")             # completed is final
    with pytest.raises(svc.OrderError, match="not found") as missing:
        svc.change_status(db, "ORD-2026-999999", svc.CONFIRMED)
    assert missing.value.status == 404


def test_reject_needs_a_reason_and_gives_the_stock_back(db):
    order = place(db)
    original = {r["ingredient_id"]: stock(db, r["ingredient_id"]) for r in order["reserved_stock"]}
    with pytest.raises(svc.OrderError, match="reason"):
        svc.change_status(db, order["order_no"], svc.REJECTED)
    done = svc.change_status(db, order["order_no"], svc.REJECTED, reason="Kitchen too busy")
    assert done["stock_state"] == "released" and done["status_history"][-1]["note"] == "Kitchen too busy"
    for r in order["reserved_stock"]:
        assert stock(db, r["ingredient_id"])["available"] == pytest.approx(original[r["ingredient_id"]]["available"] + r["qty"])


def test_a_status_change_is_refused_if_someone_else_changed_the_order_meanwhile(db, monkeypatch):
    no = place(db)["order_no"]
    stale = db.orders.find_one({"_id": no})
    svc.change_status(db, no, svc.CONFIRMED, by="first")
    real_find = db.orders.find_one
    monkeypatch.setattr(db.orders, "find_one", lambda q, *a, **k: dict(stale) if q == {"_id": no} else real_find(q, *a, **k))
    with pytest.raises(svc.OrderError, match="just changed by someone else"):
        svc.change_status(db, no, svc.REJECTED, by="second", reason="busy")     # saw PENDING, but it is CONFIRMED now
    monkeypatch.undo()
    assert db.orders.find_one({"_id": no})["status"] == svc.CONFIRMED


def test_customer_can_cancel_only_their_own_pending_order(db):
    mine = place(db)
    with pytest.raises(svc.OrderError, match="placed in this chat"):
        svc.cancel_by_customer(db, mine["order_no"], ["ORD-2026-000999"])
    cancelled = svc.cancel_by_customer(db, mine["order_no"].lower(), [mine["order_no"]])
    assert cancelled["status"] == svc.CANCELLED and cancelled["stock_state"] == "released"
    accepted = place(db)
    svc.change_status(db, accepted["order_no"], svc.CONFIRMED)
    with pytest.raises(svc.OrderError, match="call the restaurant"):
        svc.cancel_by_customer(db, accepted["order_no"], [accepted["order_no"]])


def test_phone_helpers_and_customer_view(db):
    assert svc.normalize_phone("0300-1234567") == svc.normalize_phone("+92 300 1234567") == "+923001234567"
    assert svc.normalize_phone("021 1234567") is None and svc.mask_phone("+923001234567") == "+92 3** *** 4567"
    view = svc.customer_view(place(db, order_type="dine_in", phone=None, table_no=3))
    assert view["status_text"] == "Waiting for the restaurant to accept" and view["table_no"] == 3
    assert "phone" not in str(view) and view["items"] == ["2 x Chicken Biryani"]


def test_list_filters(db):
    a = place(db)["order_no"]
    b = place(db, order_type="dine_in", phone=None, table_no=2)["order_no"]
    svc.change_status(db, b, svc.CONFIRMED)
    assert [o["order_no"] for o in svc.list_orders(db)] == [b, a]                          # newest first
    assert [o["order_no"] for o in svc.list_orders(db, statuses=[svc.PENDING])] == [a]
    assert [o["order_no"] for o in svc.list_orders(db, order_type="dine_in")] == [b]
    assert [o["order_no"] for o in svc.list_orders(db, order_nos=[a])] == [a]
    assert svc.list_orders(db, business_date="2026-01-01") == []


# ------------------------------------------------------------------ API
BODY = {"branch": "PECHS", "order_type": "pickup", "customer_name": "Ali Khan", "phone": "03001234567",
        "items": [{"menu_id": "MENU001", "quantity": 2}]}


def test_api_place_list_get_and_move_an_order(client):
    r = client.post("/orders", json=BODY)
    assert r.status_code == 201 and r.json()["total_pkr"] == 840
    no = r.json()["order_no"]
    assert client.post("/orders", json={**BODY, "items": [{"menu_id": "MENU001", "price_pkr": 1}]}).status_code == 422
    assert client.get(f"/orders/{no}").json()["status"] == "PENDING"
    assert client.get("/orders/ORD-2026-999999").status_code == 404
    assert [o["order_no"] for o in client.get("/orders", params={"status": "PENDING"}).json()] == [no]
    r = client.post(f"/orders/{no}/status", json={"status": "confirmed", "by": "Sana"})
    assert r.status_code == 200 and r.json()["status"] == "CONFIRMED"
    assert client.post(f"/orders/{no}/status", json={"status": "COMPLETED"}).status_code == 409
    assert client.post(f"/orders/{no}/status", json={"status": "CANCELLED"}).status_code == 422     # reason missing


def test_api_idempotency_key_and_rule_errors(client):
    one = client.post("/orders", json=BODY, headers={"Idempotency-Key": "abc-1"}).json()
    two = client.post("/orders", json=BODY, headers={"Idempotency-Key": "abc-1"}).json()
    assert one["order_no"] == two["order_no"]
    r = client.post("/orders", json={**BODY, "phone": None})
    assert r.status_code == 422 and "mobile number" in r.json()["detail"]


def test_api_staff_key(client, monkeypatch):
    monkeypatch.setattr(config, "STAFF_API_KEY", "s3cret")
    assert client.get("/orders").status_code == 401
    assert client.get("/orders", headers={"X-Staff-Key": "wrong"}).status_code == 401
    assert client.get("/orders", headers={"X-Staff-Key": "s3cret"}).status_code == 200
