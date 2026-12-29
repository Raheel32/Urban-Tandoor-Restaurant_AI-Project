"""The nine additions to the staff dashboard: prices and switches (app/menu_admin.py), branches, order search, sales compared,
counting notes, customer profile, recent AI questions."""
from datetime import timedelta

import pytest

from app import activity, assistant as ast, bills as bil, days as dys, menu_admin as mad, orders as svc, reports as rpt, staff as stf
from app.ingest import ingest
from chatbot.cards import menu_sections
from chatbot.catalog import Catalog
from chatbot.clock import now_pkt
from tests.test_dash import GULSHAN, PECHS, As, admin, place  # noqa: F401  (admin is a fixture)

BIRYANI, KARAHI, DRAFT = "MENU001", "MENU003", "MENU033"         # KARAHI has two sizes; DRAFT has no recipe


def shown(db, menu_id, branch=PECHS):
    return next(i for s in menu_sections(Catalog(db), db, branch) for i in s["items"] if i["menu_id"] == menu_id)


# ---------------------------------------------------------------- prices
def test_a_price_for_one_branch(db, admin):
    assert admin.do("dish.price", id=BIRYANI, price=450).status_code == 200
    assert shown(db, BIRYANI)["price_pkr"] == 450 and shown(db, BIRYANI, GULSHAN)["price_pkr"] == 420
    no = place(db)
    assert svc.get_order(db, no)["subtotal_pkr"] == 450
    assert svc.get_order(db, place(db, branch=GULSHAN, phone="03111234567"))["subtotal_pkr"] == 420
    admin.do("dish.price", id=BIRYANI, price=500)
    assert svc.get_order(db, no)["subtotal_pkr"] == 450                 # a placed order keeps its price


def test_a_price_for_every_branch_moves_the_normal_size_too(db, admin):
    assert admin.do("dish.price", id=KARAHI, price=1800, everywhere=True).status_code == 200
    d = db["menu_items"].find_one({"_id": KARAHI})
    assert d["base_price_pkr"] == 1800 and {b["price_pkr"] for b in d["branches"]} == {1800}
    assert [v["price_pkr"] for v in d["variants"]] == [1800, 3150]
    assert svc.get_order(db, place(db, items=[{"menu_id": KARAHI, "quantity": 1}]))["subtotal_pkr"] == 1800
    assert any("PKR 1,750 -> 1,800" in r["detail"] for r in activity.search(db, action="menu."))


def test_sizes(db, admin):
    full = "VAR-MENU003-FULL"
    assert admin.do("dish.size", id=KARAHI, size=full, price=3300, on=True).status_code == 200
    assert svc.get_order(db, place(db, items=[{"menu_id": KARAHI, "quantity": 1, "variant_id": full}]))["subtotal_pkr"] == 3300
    assert admin.do("dish.size", id=KARAHI, size=full, price=1750).status_code == 422       # the same as the normal size
    assert admin.do("dish.price", id=KARAHI, price=3300, everywhere=True).status_code == 422
    assert admin.do("dish.size", id=KARAHI, size=full, on=False).status_code == 200
    assert admin.do("dish.size", id=KARAHI, size="VAR-MENU003-STD", on=False).status_code == 409   # one size must stay


@pytest.mark.parametrize("bad", [0, -5, "abc", None, 999999999])
def test_a_wrong_price_is_refused(db, admin, bad):
    assert admin.do("dish.price", id=BIRYANI, price=bad).status_code == 422
    assert shown(db, BIRYANI)["price_pkr"] == 420


# ---------------------------------------------------------------- on and off
def test_switched_off_is_not_coming_soon(db, admin):
    assert admin.do("dish.switch", id=BIRYANI, on=False).status_code == 200
    card = shown(db, BIRYANI)
    assert card["note"] == "Not available right now" and not card["can_add"]
    assert shown(db, BIRYANI, GULSHAN)["can_add"]
    with pytest.raises(Exception, match="not available right now"):
        place(db)
    admin.do("menu.soon", on=False)
    assert shown(db, BIRYANI)                                          # hiding "coming soon" does not hide it
    assert admin.do("dish.switch", id=BIRYANI, on=True).status_code == 200
    assert shown(db, BIRYANI)["can_add"]


def test_a_coming_soon_dish_goes_on_sale(db, admin):
    r = admin.do("dish.switch", id=DRAFT, on=True)
    assert r.status_code == 409 and "no recipe" in r.json()["detail"]
    assert admin.do("dish.switch", id=DRAFT, on=True, without_recipe=True).status_code == 200
    assert svc.get_order(db, place(db, items=[{"menu_id": DRAFT, "quantity": 2}]))["subtotal_pkr"] == 2100
    assert not shown(db, DRAFT, GULSHAN)["can_add"]
    assert DRAFT not in [s["name"] for s in admin.get("menu").json()["soon"]]


def test_an_import_keeps_the_changes_of_the_staff(db, admin, workbooks):
    admin.do("dish.price", id=BIRYANI, price=450)
    admin.do("dish.price", id=KARAHI, price=1800, everywhere=True)
    admin.do("dish.switch", id="MENU002", on=False)
    admin.do("branch.address", address="Shop 4, Main Tariq Road, Karachi")
    ingest(db, *workbooks, skip_embeddings=True, vector_index=False)
    assert shown(db, BIRYANI)["price_pkr"] == 450 and shown(db, BIRYANI, GULSHAN)["price_pkr"] == 420
    assert [v["price_pkr"] for v in db["menu_items"].find_one({"_id": KARAHI})["variants"]] == [1800, 3150]
    assert shown(db, "MENU002")["status"] == "PAUSED"
    assert db["branches"].find_one({"_id": PECHS})["address_demo"].startswith("Shop 4")


def test_who_may_change_the_menu(client, db, admin):
    waiter, boss = As(client, db, "waiter"), As(client, db, "manager", branch_ids=[PECHS])
    assert waiter.do("dish.price", id=BIRYANI, price=1).status_code == 403
    assert boss.do("dish.price", id=BIRYANI, price=430).status_code == 200
    assert boss.do("dish.price", id=BIRYANI, price=1, everywhere=True).status_code == 403
    assert boss.do("dish.switch", id=BIRYANI, on=False, everywhere=True).status_code == 403
    assert boss.do("dish.size", id=KARAHI, size="VAR-MENU003-FULL", price=1).status_code == 403
    assert boss.do("dish.price", branch=GULSHAN, id=BIRYANI, price=1).status_code == 403


def test_two_people_at_once(db, admin):
    old = mad._dish(db, BIRYANI)
    mad.set_price(db, BIRYANI, [PECHS], 450)
    with pytest.raises(mad.MenuAdminError, match="just changed"):
        mad._save(db, "menu_items", old, {"branches": {PECHS: {"price_pkr": 1}}}, "x", mad.now_pkt())


# ---------------------------------------------------------------- branches
def test_branches_are_for_admins(client, db, admin):
    boss = As(client, db, "manager")
    assert boss.get("branches").status_code == 403 and boss.do("table.add").status_code == 403
    rows = admin.get("branches").json()["rows"]
    assert [(r["id"], r["table_count"], r["seats"]) for r in rows] == [(PECHS, 18, 72), (GULSHAN, 24, 112)]
    assert admin.do("table.add", branch_id=GULSHAN, seats=8, area="Roof").status_code == 200
    g = admin.get("branches").json()["rows"][1]
    assert g["table_count"] == 25 and g["tables"][-1]["label"] == "Table 25" and g["seats"] == 120
    tid = g["tables"][-1]["table_id"]
    assert admin.do("table.save", table_id=tid, seats=6, active=False).status_code == 200
    assert admin.get("branches").json()["rows"][1]["table_count"] == 24
    assert admin.do("branch.address", address="x").status_code == 422


# ---------------------------------------------------------------- search
def test_order_search(client, db, admin):
    no = place(db)
    other = place(db, branch=GULSHAN, phone="03111234567")
    db["orders"].update_one({"_id": no}, {"$set": {"business_date": "2026-01-01"}})

    def find(q):
        return [r["no"] for r in admin.get("search", q=q).json()["rows"]]
    for q in (no, "#" + no[-4:], no[-6:], str(int(no[-6:])), "ali", "0300 1234567", "1234567"):
        assert no in find(q), q
    assert find("nobody") == [] and find(".*") == [] and find("a") == []
    assert other not in find("ali")
    assert As(client, db, "kitchen", branch_ids=[PECHS]).get("search", branch=GULSHAN, q="ali").status_code == 403


# ---------------------------------------------------------------- reports, day close, pairings
def paid(db, **kw):
    b = bil.create_bill(db, order_nos=[place(db, **kw)])
    bil.record_payment(db, b["bill_no"], method="cash", amount=b["balance"], received=b["balance"])
    return b["total"]


def test_sales_by_type_and_the_period_before(db, admin):
    admin.do("day.start", opening_float=0)
    total = paid(db) + paid(db, order_type="dine_in", table_no=3, phone="03111234567")
    r = admin.get("reports", x="").json()
    assert {x["type"] for x in r["by_type"]} == {"Pickup", "Dine-in"}
    assert sum(x["net_sales"] for x in r["by_type"]) == r["totals"]["net_sales"] == total
    assert r["before"]["totals"]["net_sales"] == 0 and r["still_open"]
    days = admin.get("reports", **{"from": "2026-03-08", "to": "2026-03-14"}).json()
    assert (days["before"]["from"], days["before"]["to"]) == ("2026-03-01", "2026-03-07") and not days["still_open"]
    assert rpt.sales(db)["by_type"]


def test_counting_the_notes(db, admin):
    admin.do("day.start", opening_float=5000)
    assert admin.get("day").json()["notes"][0] == 5000
    wrong = admin.do("day.close", counted=5000, notes={"1000": 4})
    assert wrong.status_code != 200 and "add up" in wrong.json()["detail"]
    assert admin.do("day.close", counted=5000, notes={"3": 1}).status_code != 200
    assert admin.do("day.close", counted=5000, notes={"1000": 4, "500": 2, "100": 0}).status_code == 200
    assert admin.get("day").json()["history"][0]["notes"] == {"1000": 4, "500": 2}
    assert dys.count_notes(None) == ({}, 0)


def test_pairings_give_the_dish_ids(db, admin):
    for i in range(4):
        place(db, phone=f"0300123450{i}", items=[{"menu_id": BIRYANI, "quantity": 1}, {"menu_id": "MENU029", "quantity": 1}])
    db["orders"].update_many({}, {"$set": {"status": "COMPLETED"}})
    admin.do("pairings.count")
    rows = admin.get("pairings").json()["rows"]
    assert rows and set(rows[0]["ids"]) == {BIRYANI, "MENU029"}
    assert next(d for d in admin.get("deals").json()["dishes"] if d["id"] == BIRYANI)["price"] == 420


# ---------------------------------------------------------------- customers and Ask AI
def test_a_customer_profile(client, db, admin):
    from app import customers as cus
    phone = cus.register(db, phone="03001234567", name="Ali Khan", pin="4826")
    phone = db["customers"].find_one()["_id"]
    cus.remember_address(db, phone, address="House 7, Block 2, PECHS", landmark="Near the park")
    for i in range(5):
        no = place(db, phone="03001234567")
        db["orders"].update_one({"_id": no}, {"$set": {"status": "COMPLETED" if i else "CANCELLED", "customer_account": phone}})
    p = admin.get("customer", phone=phone).json()
    assert p["completed"] == 4 and p["spent"] == 4 * 420 and p["average"] == 420 and len(p["last"]) == 3
    assert p["addresses"][0]["landmark"] == "Near the park" and p["points"] == 0
    assert admin.get("customer", phone="1").status_code == 404
    assert As(client, db, "waiter").get("customer", phone=phone).status_code == 403


def test_recent_questions_are_private_and_can_be_judged(client, db, admin):
    me = stf.get_user(db, "admin")
    for i in range(25):
        qid = ast.remember(db, me, PECHS, f"Question {i}", ast.AssistantReply("Answer", [], False, 0.1, None))
    rows = admin.get("questions").json()["rows"]
    assert len(rows) == 10 and db[ast.QUESTIONS].count_documents({}) == ast.KEEP_QUESTIONS
    assert admin.get("questions", branch=GULSHAN).json()["rows"] == []
    boss = As(client, db, "manager")
    assert boss.get("questions").json()["rows"] == [] and boss.do("ask.vote", id=qid, helpful=True).status_code == 404
    assert admin.do("ask.vote", id=qid, helpful=False).status_code == 200
    assert activity.search(db, action="assistant.not_helpful")


# ---------------------------------------------------------------- the new Home and the order board
def finish(db, no, when=None):
    for status in (svc.CONFIRMED, svc.READY, svc.COMPLETED):
        svc.change_status(db, no, status, by="test")
    if when:                                                          # as if it was sold on another day
        history = [{**h, "at": when.isoformat()} for h in db["orders"].find_one({"_id": no})["status_history"]]
        db["orders"].update_one({"_id": no}, {"$set": {"business_date": when.date().isoformat(), "status_history": history}})


def test_the_board_shows_each_role_its_columns(client, db, admin):
    place(db)
    admin.do("day.start", opening_float=5000)
    both = admin.get("board").json()
    assert len(both["new"]) == 1 and both["cooking"] == [] and both["ready"] == [] and both["out"] == []
    cook, waiter, cashier = As(client, db, "kitchen"), As(client, db, "waiter"), As(client, db, "cashier")
    assert "new" not in cook.get("board").json() and "out" not in cook.get("board").json()
    assert len(waiter.get("board").json()["new"]) == 1
    # who makes orders sees what is cooking (to cancel their own order), but cannot mark it ready
    assert "cooking" in waiter.get("board").json() and "cooking" in cashier.get("board").json()
    no = place(db, phone="03111234567")
    svc.change_status(db, no, svc.CONFIRMED)
    assert waiter.do("order.status", order_no=no, status="READY").status_code == 403
    assert {"ready", "out"} <= set(cashier.get("board").json()) and "new" not in cashier.get("board").json()
    assert As(client, db, "host").get("board").status_code == 403


def test_home_shows_money_only_to_money_roles(client, db, admin):
    admin.do("day.start", opening_float=5000)
    finish(db, place(db))
    home = admin.get("home").json()
    assert home["completed"] == 1 and home["types"][0]["type"] == "pickup" and home["types"][0]["sales"] == home["sales"] > 0
    assert home["best"] == [{"dish": "Chicken Biryani", "sold": 1}]
    kitchen = As(client, db, "kitchen").get("home").json()
    assert kitchen["completed"] == 1 and kitchen["best"] and "sales" not in kitchen and "types" not in kitchen
    assert admin.get("today").json()["sales"] == home["sales"]
    assert client.get(f"/dash/{PECHS}/screen/today", headers=As(client, db, "host").h).json()["sales"] is None


def test_the_sales_chart_puts_last_week_next_to_this_week(client, db, admin):
    admin.do("day.start", opening_float=5000)
    now = now_pkt()
    earlier, later = now - timedelta(days=7, minutes=1), now - timedelta(days=7) + timedelta(minutes=1)
    finish(db, place(db))
    finish(db, place(db, phone="03111234567"), earlier)
    finish(db, place(db, phone="03121234567"), later)
    t = admin.get("trends").json()
    price = admin.get("home").json()["sales"]
    assert len(t["days"]) == 7 and t["days"][-1]["date"] == now.date().isoformat() and t["days"][-1]["sales"] == price
    if earlier.date() == later.date() == (now - timedelta(days=7)).date():                # not in the minute around midnight
        assert t["days"][-1]["before"] == 2 * price and t["last_week"]["sales"] == price and t["last_week"]["completed"] == 1
    assert As(client, db, "cashier").get("trends").status_code == 403
