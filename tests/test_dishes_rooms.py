"""New dishes, room prices, the bill on WhatsApp, the Raast code on the customer's order, and Day close in words."""
import pytest

from app import bills as bil, ingest, menu_admin, orders as svc, raast, reservations as rsv, rooms, table_access as tac
from app.documents import build_documents
from chatbot.cards import menu_sections
from chatbot.catalog import Catalog
from tests.test_billing_extras import picture
from tests.test_dash import GULSHAN, PECHS, As, admin     # noqa: F401
from tests.test_staff_orders_raast import new, on

DISH = {"name": "Peshawari Namkeen Tikka", "category_id": "CAT-PK", "price": 1900, "description": "Creamy, mild", "minutes": 30}


@pytest.fixture
def open_day(db, admin):
    admin.do("day.start", opening_float=5000)
    rsv.ensure_tables(db)
    return db


def add(who, **body):
    return who.client.post(f"/dash/{PECHS}/do/dish.add", json={**DISH, **body}, headers=who.h)


def seen(db, name="Peshawari Namkeen Tikka", branch=PECHS):
    return next((d for s in menu_sections(Catalog(db), db, branch) for d in s["items"] if d["name"] == name), None)


# ---------------------------------------------------------------- a new dish
def test_a_new_dish_is_hidden_until_it_is_put_on_sale(client, db, admin, open_day):
    ing = db["ingredients"].find_one()["_id"]
    assert add(As(client, db, "cashier")).status_code == 403
    r = add(admin, image=picture(), recipe=[{"id": ing, "qty": 0.001}], everywhere=True)
    assert r.status_code == 200, r.text
    key = r.json()["id"]
    assert key == "MENU5001" and seen(db) is None and Catalog(db).get(key) is None                   # customers, cart and AI
    assert not any(d.source_id == key for d in build_documents(db))
    assert key not in client.get("/chat/menu", params={"branch": "PECHS"}).text
    assert new(admin, items=[{"menu_id": key, "quantity": 1}]).status_code >= 400                    # nobody can order it
    row = next(d for d in admin.get("menu").json()["dishes"] if d["id"] == key)
    assert row["hidden"] and row["draft"] and row["mine"] and row["price"] == 1900
    assert admin.do("dish.switch", id=key, on=True).status_code == 200
    assert seen(db)["can_add"] is True and seen(db, branch=GULSHAN)["can_add"] is False              # only where it was switched on
    o = new(admin, items=[{"menu_id": key, "quantity": 2}], key="n")
    assert o.status_code == 200 and "3,800" in o.json()["message"]
    assert client.get(f"/chat/images/{key}").headers["content-type"] == "image/webp"
    assert admin.do("dish.delete", id=key).status_code == 409                                        # it was ordered


@pytest.mark.parametrize("bad", [{"name": "ab"}, {"name": "chicken  BIRYANI"}, {"category_id": "CAT-NO"}, {"price": 0}, {"price": "x"},
                                 {"minutes": 999}, {"recipe": [{"id": "ING-NO", "qty": 1}]}, {"recipe": [{"id": "ING001", "qty": "nan"}]},
                                 {"recipe": [{"id": "ING001", "qty": 0}]}])
def test_a_dish_with_mistakes_is_not_saved(db, admin, bad):
    assert add(admin, **bad).status_code >= 400
    assert db["menu_items"].count_documents({"added_in_app": True}) == 0


def test_change_and_delete_a_dish_that_was_added_here(db, admin):
    key = add(admin).json()["id"]
    assert add(admin, name="Second dish").json()["id"] == "MENU5002"
    edit = lambda **x: admin.client.post(f"/dash/{PECHS}/do/dish.edit", json={**DISH, "id": key, **x}, headers=admin.h)      # noqa: E731
    assert edit(name="Namkeen Tikka").status_code == 200 and db["menu_items"].find_one({"_id": key})["item_name"] == "Namkeen Tikka"
    assert edit(name="Second dish").status_code == 409
    assert edit(id="MENU001").status_code == 409                                                    # from the data files
    broken = add(admin, name="Third dish", image="data:image/png;base64,aGVsbG8=").json()
    assert broken["id"] and "photo was not saved" in broken["message"]
    assert admin.do("dish.delete", id=key).status_code == 200 and db["menu_items"].find_one({"_id": key}) is None
    assert admin.do("dish.delete", id="MENU001").status_code == 409


def test_an_import_with_prune_keeps_own_dishes(db, admin):
    key = add(admin).json()["id"]
    left = [d for d in db["menu_items"].find({"_id": "MENU001"})]
    ingest.upsert_collection(db["menu_items"], left, prune=True)
    assert {d["_id"] for d in db["menu_items"].find()} == {"MENU001", key}


# ---------------------------------------------------------------- room prices
HALL = {"area": "Family hall", "percent": 10, "fee": 2000, "tables": [3, 4]}


def test_a_room_price_from_the_table_to_the_bill(client, db, admin, open_day):
    boss, cashier = As(client, db, "manager"), As(client, db, "cashier")
    assert cashier.do("rooms.save", rooms=[HALL]).status_code == 403
    assert boss.do("rooms.save", rooms=[HALL]).status_code == 200
    table = tac.get(db, PECHS, 3)
    view = tac.guest_view(db, {"branch_id": PECHS, "table_no": 3})
    assert "10% more" in view["room"] and "2,000" in view["room"] and not view["verified"]           # told before the PIN
    assert tac.guest_view(db, {"branch_id": PECHS, "table_no": 9})["room"] is None
    draft = svc.prepare_order(db, branch=PECHS, order_type="dine_in", customer_name="Ali", table_no=3, items=[{"menu_id": "MENU001", "quantity": 1}])
    assert "Family hall" in draft["charges_note"][0]
    first = new(cashier, type="dine_in", table_no=3, name="Table 3").json()["order_no"]
    boss.do("rooms.save", rooms=[{**HALL, "percent": 30}])                                           # later: not for this order
    b = bil.get_bill(db, cashier.do("bill.create", order_no=first).json()["bill_no"])
    assert [(c["label"], c["amount"]) for c in b["charges"]] == [("Family hall", 84), ("Family hall charge", 2000)] and b["total"] == 2924
    second = new(cashier, type="dine_in", table_no=3, name="Table 3", key="2").json()["order_no"]
    assert svc.get_order(db, second)["table_visit"] == table["visit"]
    b2 = bil.get_bill(db, cashier.do("bill.create", order_no=second).json()["bill_no"])
    assert [c["id"] for c in b2["charges"]] == ["room-percent"]                                      # the room itself only once
    take_away = new(cashier, key="3", pay=True).json()["bill_no"]
    assert bil.get_bill(db, take_away)["charges"] == []
    refused = cashier.do("bill.charge", bill_no=b["bill_no"], remove="room-fee")
    assert refused.status_code >= 400 and bil.get_bill(db, b["bill_no"])["total"] == 2924
    assert admin.do("bill.charge", bill_no=b["bill_no"], remove="room-fee").status_code == 200
    assert "approved by" in db["activity_log"].find_one({"action": "bill.charge", "detail": {"$regex": "removed"}})["detail"]


def test_tables_move_in_and_out_of_a_room(db, admin, open_day):
    area = lambda n: db["tables"].find_one({"branch_id": PECHS, "table_no": n})["area"]                # noqa: E731
    db["tables"].update_one({"branch_id": PECHS, "table_no": 8}, {"$set": {"area": "Rooftop"}})
    rooms.save(db, PECHS, [HALL], by="x")
    assert (area(3), area(4), area(5), area(8)) == ("Family hall", "Family hall", rooms.MAIN, "Rooftop")
    rooms.save(db, PECHS, [{**HALL, "area": "Lounge", "tables": [4]}], by="x")
    assert (area(3), area(4)) == (rooms.MAIN, "Lounge")
    rooms.save(db, PECHS, [], by="x")
    assert area(4) == rooms.MAIN and area(8) == "Rooftop" and rooms.for_table(db, PECHS, 4) is None


@pytest.mark.parametrize("bad", [{"area": ""}, {"area": "main hall"}, {"percent": 0, "fee": 0}, {"percent": 90}, {"fee": -5}, {"tables": []}, {"tables": [999]}])
def test_rooms_that_make_no_sense_are_refused(db, open_day, bad):
    with pytest.raises(ValueError):
        rooms.save(db, PECHS, [{**HALL, **bad}], by="x")
    with pytest.raises(rooms.RoomError, match="one room"):
        rooms.save(db, PECHS, [HALL, {**HALL, "area": "Lounge"}], by="x")
    assert rooms.get(db, PECHS) == []


# ---------------------------------------------------------------- the bill on WhatsApp
def test_the_bill_as_a_whatsapp_message(client, db, admin, open_day):
    cashier = As(client, db, "cashier")
    no = new(cashier, type="pickup", name="Ali Khan", phone="0300 1234567", pay=True).json()["bill_no"]
    admin.do("bill.discount", bill_no=no, kind="amount", value=40, reason="Complaint", detail="cold food")
    d = cashier.get("bill-share", bill_no=no).json()
    assert d["link"].startswith("https://wa.me/923001234567?text=") and "%0A" in d["link"]
    assert "*Total: PKR 800*" in d["text"] and "Still to pay: PKR 800" in d["text"] and "cold food" not in d["text"]
    assert cashier.get("bill-share", bill_no=no, phone="0321 7654321").json()["link"].startswith("https://wa.me/923217654321?")
    assert cashier.get("bill-share", bill_no=no, phone="12").json()["link"] is None
    assert cashier.do("bill.whatsapp", bill_no=no, phone="0300 1234567").status_code == 200
    assert "1234567" not in db["activity_log"].find_one({"action": "bill.whatsapp"})["detail"]
    assert admin.get("bill-share", branch=GULSHAN, bill_no=no).status_code == 404
    assert As(client, db, "kitchen").get("bill-share", bill_no=no).status_code == 403


# ---------------------------------------------------------------- Raast on the customer's order
def test_the_customer_sees_the_code_until_staff_saw_the_money(db, admin, open_day):
    no = new(admin, type="delivery", name="Ali Khan", phone="0300 1234567", address="House 4, Block 2, PECHS, Karachi", payment="online").json()["order_no"]
    get = lambda: svc.get_order(db, no)                                                               # noqa: E731
    assert raast.for_order(db, get()) is None                                                         # the QR is switched off
    on(db)
    assert raast.for_order(db, get())["amount"] == get()["total_pkr"]
    bill = bil.create_bill(db, order_nos=[no])
    assert raast.for_bill(db, bill)
    svc.confirm_transfer(db, no, by="Sana")
    assert raast.for_order(db, get()) is None and raast.for_bill(db, bill) is None                    # never paid twice
    asked = {**get(), "status": svc.PENDING, "call_to_confirm": {"reasons": ["first order"], "confirmed_by": None},
             "payment": {"choice": "online", "status": "unpaid", "transfer": {"received_by": None}}}
    assert raast.for_order(db, asked) is None and raast.waits_for_call(db, asked)                     # first the call, then the money
    cash = new(admin, type="pickup", name="Ali Khan", phone="0300 1234567", key="c").json()["order_no"]
    assert raast.for_order(db, svc.get_order(db, cash)) is None


# ---------------------------------------------------------------- Day close
def test_the_count_explains_itself(client, db, admin, open_day):
    b = new(admin, pay=True).json()["bill_no"]
    admin.do("bill.pay", bill_no=b, method="cash", tip=60)
    admin.do("day.move", kind="OUT", amount=300, reason="Ice")
    c = admin.get("day", counted=5000).json()["count"]
    p = c["parts"]
    assert p == {"opening": 5000, "sales": 840, "tips": 60, "refunds": 0, "cash_in": 0, "cash_out": 300}
    assert p["opening"] + p["sales"] + p["tips"] + p["cash_in"] - p["cash_out"] - p["refunds"] == c["expected"] == 5600
    assert admin.get("day").json()["count"] is None                                                  # still a blind count
