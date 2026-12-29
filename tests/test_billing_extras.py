"""Extra charges, pay-and-print, bill search, Foodpanda, attendance, dish labels, the menu QR and the app's banners."""
import base64
import io
from datetime import datetime, timedelta

import pytest

from app import attendance as att, bills as bil, charges as chg, days, menu_admin, orders as svc, reports, tickets as tkt
from app import print_settings as pst
from chatbot.clock import now_pkt
from tests.test_dash import GULSHAN, PECHS, As, admin     # noqa: F401
from tests.test_staff_orders_raast import new


@pytest.fixture
def open_day(db, admin):
    admin.do("day.start", opening_float=5000)
    return db


@pytest.fixture
def bill(client, db, admin, open_day):
    return new(admin, pay=True).json()["bill_no"]                 # 2 x Chicken Biryani = 840


# ---------------------------------------------------------------- extra charges
def test_only_a_manager_makes_the_list_and_the_cashier_picks(client, db, admin, bill):
    cashier, boss = As(client, db, "cashier"), As(client, db, "manager")
    rows = [{"label": "Birthday set-up", "kind": "amount", "value": 1500}, {"label": "Service charge", "kind": "percent", "value": 5}]
    assert cashier.do("charges.save", charges=rows).status_code == 403
    assert boss.do("charges.save", charges=rows).status_code == 200
    ready = cashier.get("bill", bill_no=bill).json()["ready_charges"]
    assert bil.get_bill(db, bill)["total"] == 840                                     # nothing is added by itself
    for c in ready:
        assert cashier.do("bill.charge", bill_no=bill, id=c["id"]).status_code == 200
    assert cashier.do("bill.charge", bill_no=bill, id=ready[0]["id"]).status_code == 409      # not twice
    assert cashier.do("bill.charge", bill_no=bill, label="Cake cutting", value=200).status_code == 200
    b = bil.get_bill(db, bill)
    assert b["total"] == 840 + 1500 + 42 + 200
    text = bil.receipt_text(b, for_customer=True)
    assert "Birthday set-up" in text and "Service charge 5%" in text and "Cake cutting" in text
    assert [c["amount_pkr"] for c in bil.customer_receipt(b)["charges"]] == [1500, 42, 200]
    log = list(db["activity_log"].find({"action": "bill.charge"}))
    assert len(log) == 3 and all(x["by"] for x in log)


def test_a_percent_charge_follows_the_discount(client, db, admin, bill):
    admin.do("charges.save", charges=[{"label": "Service charge", "kind": "percent", "value": 10}])
    ready = chg.get(db, PECHS)["charges"][0]["id"]
    admin.do("bill.charge", bill_no=bill, id=ready)
    assert admin.do("bill.discount", bill_no=bill, kind="amount", value=40, reason="Regular guest").status_code == 200
    assert bil.get_bill(db, bill)["total"] == 800 + 80
    admin.do("bill.charge", bill_no=bill, remove=ready)
    assert bil.get_bill(db, bill)["total"] == 800


def test_no_new_charge_after_the_first_payment(client, db, admin, bill):
    admin.do("bill.charge", bill_no=bill, label="Packing", value=60)
    assert admin.do("bill.pay", bill_no=bill, method="cash", amount=100).status_code == 200
    assert admin.do("bill.charge", bill_no=bill, label="More", value=60).status_code == 409
    assert admin.do("bill.charge", bill_no=bill, remove=bil.get_bill(db, bill)["charges"][0]["id"]).status_code == 409
    assert bil.get_bill(db, bill)["balance"] == 800


@pytest.mark.parametrize("bad", [{"label": "", "value": 5}, {"label": "Packing", "value": 0}, {"label": "Packing", "value": -50},
                                 {"label": "Service", "kind": "percent", "value": 80}, {"label": "Packing", "value": "abc"}])
def test_charges_that_make_no_sense_are_refused(db, bad):
    with pytest.raises(ValueError):
        chg.save(db, PECHS, [bad], by="x")


# ---------------------------------------------------------------- pay and print, search
def test_one_button_takes_the_money_and_prints(client, db, admin, bill):
    assert "print" not in admin.do("bill.pay", bill_no=bill, method="cash", amount=40).json()
    r = admin.do("bill.pay", bill_no=bill, method="cash", print=True).json()
    assert r["paid"] and "TOTAL (PKR)" in r["print"]["html"] and bill in r["print"]["html"]


def test_bills_are_found_by_number_and_name(client, db, admin, open_day):
    r = new(admin, pay=True, name="Sana Tariq").json()
    cashier = As(client, db, "cashier")
    for text in (r["bill_no"], r["bill_no"].lower(), "bill 1".replace(" ", "-"), "1", "sana"):
        assert [b["bill_no"] for b in cashier.get("search", q=text).json()["bills"]] == [r["bill_no"]], text
    assert cashier.get("search", q=r["bill_no"]).json()["rows"] == []                    # clearly a bill, not an order
    assert As(client, db, "kitchen").get("search", q="1").json()["bills"] == []          # money only for the money roles
    assert admin.get("search", branch=GULSHAN, q="1").json()["bills"] == []


# ---------------------------------------------------------------- Foodpanda
def test_a_foodpanda_order_from_the_tablet_to_the_reports(client, db, admin, open_day):
    cashier = As(client, db, "cashier")
    assert new(cashier, type="foodpanda").status_code >= 400                                  # its number is needed
    no = new(cashier, type="foodpanda", foodpanda_no="#ab12-xyz", pay=True).json()
    assert "bill_no" not in no
    no = no["order_no"]
    o = svc.get_order(db, no)
    assert o["status"] == svc.CONFIRMED and o["partner"] == {"id": "foodpanda", "ref": "AB12-XYZ"}
    again = new(cashier, type="foodpanda", foodpanda_no="AB12-XYZ", key="other")
    assert again.status_code == 409 and no in again.json()["detail"]
    assert "FOODPANDA" in tkt.kitchen_ticket(o)
    for s in (svc.READY, svc.COMPLETED):
        svc.change_status(db, no, s, by="Sana")
    b = bil.get_bill(db, svc.get_order(db, no)["bill_no"])
    assert b["status"] == bil.PAID and b["payments"][0]["method"] == "foodpanda" and b["payments"][0]["reference"] == "AB12-XYZ"
    t = days.day_totals(db, days.current_day(db, PECHS))
    assert t["sales_by_method"]["foodpanda"] == 840 == t["net_sales"] and t["expected_cash"] == 5000      # not in the drawer
    assert admin.get("day").json()["totals"]["foodpanda"] == 840
    s = reports.sales(db, branch_id=PECHS)
    assert s["totals"]["foodpanda"] == 840 and s["by_type"][0]["type"] == "Foodpanda"
    assert admin.get("home").json()["types"][0]["type"] == "foodpanda"


def test_foodpanda_is_not_a_way_to_pay_other_bills(client, db, admin, bill):
    assert admin.do("bill.pay", bill_no=bill, method="foodpanda", reference="X123").status_code >= 400
    no = new(admin, type="foodpanda", foodpanda_no="AAA111", key="f").json()["order_no"]
    mine = admin.do("bill.create", order_no=no).json()["bill_no"]
    assert admin.do("bill.pay", bill_no=mine, method="cash").status_code >= 400
    assert admin.do("bill.pay", bill_no=mine, method="foodpanda").status_code == 200


def test_foodpanda_food_that_leaves_after_closing_is_settled_later(client, db, admin, open_day):
    no = new(admin, type="foodpanda", foodpanda_no="AAA222").json()["order_no"]
    svc.change_status(db, no, svc.READY)
    assert admin.do("day.close", counted=5000, float_left=5000).status_code == 200
    svc.change_status(db, no, svc.COMPLETED)                                         # the food is gone: this must always work
    bill = svc.get_order(db, no)["bill_no"]
    assert bil.get_bill(db, bill)["status"] == bil.UNPAID
    admin.do("day.start", opening_float=5000)
    assert admin.do("bill.pay", bill_no=bill, method="foodpanda").status_code == 200


# ---------------------------------------------------------------- attendance
T0 = datetime(2026, 12, 28, 18, 0, 5, tzinfo=now_pkt().tzinfo)


@pytest.fixture
def sana(client, db, admin):
    As(client, db, "cashier")
    u = db["staff_users"].find_one({"role": "cashier"})
    return {"username": u["_id"], "name": u["name"]}


def test_everybody_checks_in_for_themselves(client, db, admin, open_day):
    cook = As(client, db, "kitchen")
    assert cook.get("home").json()["me"]["in"] is False
    assert cook.do("attendance.in", username="somebody.else").status_code == 200
    assert cook.do("attendance.in").status_code == 409                               # pressed twice
    assert cook.get("home").json()["me"]["in"] is True
    assert db["attendance"].count_documents({}) == 1
    assert db["attendance"].find_one()["username"] == db["staff_users"].find_one({"role": "kitchen"})["_id"]
    assert cook.do("attendance.out").status_code == 200 and cook.do("attendance.out").status_code == 409
    assert cook.get("attendance").status_code == 403 and cook.do("attendance.correct", status="ABSENT").status_code == 403


def test_a_night_shift_counts_for_the_day_it_started(db, sana):
    att.check_in(db, sana, PECHS, lambda: T0)
    att.check_out(db, sana, lambda: T0 + timedelta(hours=8, minutes=30))             # 02:30, the next day
    s = att.sheet(db, PECHS, "2026-12-28", T0 + timedelta(days=1))
    row = next(r for r in s["rows"] if r["username"] == sana["username"])
    assert (row["status"], row["minutes"], row["working"]) == ("PRESENT", 510, False)
    assert s["months"][0]["PRESENT"] == 1 and s["months"][0]["minutes"] == 510


def test_a_forgotten_check_out_is_not_guessed(db, sana):
    att.check_in(db, sana, PECHS, lambda: T0)
    later = T0 + timedelta(days=1)
    att.check_in(db, sana, PECHS, lambda: later)                                     # the next day works normally
    row = next(r for r in att.sheet(db, PECHS, "2026-12-28", later)["rows"] if r["username"] == sana["username"])
    assert row["forgot"] and row["minutes"] == 0
    d = att.correct(db, branch_id=PECHS, username=sana["username"], date="2026-12-28", status="PRESENT", version=row["version"],
                    stays=[{"in": "18:00", "out": "02:00"}], note="Forgot", by="Asif", now_fn=lambda: later)
    assert d["stays"][0]["in"] == T0.isoformat() and att._minutes(d) == 479          # the check-in keeps its seconds
    log = db["activity_log"].find_one({"action": "attendance.corrected"})
    assert "18:00-? -> Present 18:00-02:00" in log["detail"] and log["by"] == "Asif"


@pytest.mark.parametrize("change", [{"status": "ABSENT", "stays": [{"in": "10:00", "out": "12:00"}]}, {"status": "HOLIDAY"},
                                    {"date": "2027-01-05"}, {"date": "2026-01-05"}, {"stays": [{"in": "25:00", "out": ""}]},
                                    {"stays": [{"in": "10:00", "out": "14:00"}, {"in": "13:00", "out": "15:00"}]},
                                    {"username": "nobody"}, {"version": 7}])
def test_corrections_that_cannot_be_right(db, sana, change):
    body = {"branch_id": PECHS, "username": sana["username"], "date": "2026-12-27", "status": "PRESENT", "stays": [], **change}
    with pytest.raises(att.AttendanceError):
        att.correct(db, by="Asif", now_fn=lambda: T0, **body)
    assert db["attendance"].count_documents({}) == 0


# ---------------------------------------------------------------- labels, menu QR, banners
def test_labels_on_a_dish(client, db, admin):
    dish = lambda: next(d for s in client.get("/chat/menu", params={"branch": "PECHS"}).json()["sections"] for d in s["items"]     # noqa: E731
                        if d["menu_id"] == "MENU001")
    assert dish()["special"] is False and dish()["veg"] is False
    assert As(client, db, "cashier").do("dish.marks", id="MENU001", special=True).status_code == 403
    assert admin.do("dish.marks", id="MENU001", special=True).status_code == 200
    item = db["menu_items"].find_one({"_id": "MENU001"})
    assert item["chef_special"] is True
    db["menu_items"].update_one({"_id": "MENU001"}, {"$unset": {"chef_special": ""}})         # an import writes the files again
    menu_admin.reapply(db)
    assert db["menu_items"].find_one({"_id": "MENU001"})["chef_special"] is True
    admin.do("dish.marks", id="MENU001", veg="yes")
    assert db["menu_items"].find_one({"_id": "MENU001"})["dietary_hint"] == "Vegetarian"
    assert menu_admin.veg_mark({"dietary_hint": "Vegetarian candidate - verify recipe"}) == ""         # a guess is no mark
    assert admin.do("dish.marks", id="MENU001", veg="maybe").status_code >= 400


def test_the_menu_qr_never_stands_next_to_the_payment_qr(db, monkeypatch):
    monkeypatch.setattr(tkt.config, "CUSTOMER_APP_URL", "https://app.example.pk")
    b = {"bill_no": "B1", "branch_name": "PECHS", "created_at": "2026-12-28T10:00:00", "customer": "Ali", "lines": [], "subtotal": 10, "tax": 0,
         "total": 10, "paid": 10, "tips": 0, "balance": 0, "status": "PAID", "payments": [], "tax_percent": None}
    off = pst.get(db, PECHS)
    assert "Order again" not in tkt.page(tkt.bill_tickets(b, off))
    on = pst.save(db, PECHS, {"menu_qr": True}, by="Asif")
    assert "Order again" in tkt.page(tkt.bill_tickets(b, on))
    pay = {"amount": 10, "image": "data:x", "title": "UT"}
    html = tkt.page(tkt.bill_tickets({**b, "status": "UNPAID"}, on, pay))
    assert "Scan to pay" in html and "Order again" not in html
    assert "Order again" not in tkt.page(tkt.bill_tickets({**b, "status": "UNPAID"}, on))


def picture(w=1600, h=900) -> str:
    from PIL import Image
    f = io.BytesIO()
    Image.new("RGB", (w, h), "#8e2a1e").save(f, "JPEG")
    return "data:image/jpeg;base64," + base64.b64encode(f.getvalue()).decode()


def test_banners_from_the_dashboard_to_the_app(client, db, admin):
    seen = lambda b="PECHS": client.get("/chat/banners", params={"branch": b}).json()               # noqa: E731
    admin.do("banner.deals", on=False)
    assert seen() == []
    assert admin.do("banner.save", title="Friday BBQ", image="").status_code >= 400                 # a photo is needed
    assert admin.do("banner.save", title="Friday BBQ", image="data:image/jpeg;base64,aGVsbG8=").status_code >= 400   # not a photo
    assert db["banners"].count_documents({}) == 0 and As(client, db, "cashier").get("banners").status_code == 403
    assert admin.do("banner.save", title="Friday BBQ", image=picture(), link="dish", dish_id="MENU001").status_code == 200
    b = seen()[0]
    assert b["open"]["kind"] == "dish" and b["open"]["category"] and seen("Gulshan") == []            # this branch only
    photo = client.get(b["image"])
    assert photo.status_code == 200 and photo.headers["content-type"] == "image/webp"
    admin.do("dish.switch", id="MENU001", on=False)
    from app import banners
    from chatbot.catalog import Catalog
    assert banners.for_customers(db, Catalog(db), PECHS, now_pkt()) == []                            # the dish is not on sale now
    admin.do("banner.save", id=b["id"], title="Friday BBQ", link="", until="2026-01-01")
    assert seen() == []                                                                          # over
    admin.do("banner.save", id=b["id"], title="Friday BBQ", link="", until="", everywhere=True)
    assert len(seen()) == len(seen("Gulshan")) == 1
    assert admin.do("banner.delete", id=b["id"]).status_code == 200
    assert client.get(b["image"]).status_code == 404 and db["banner_photos"].count_documents({}) == 0
