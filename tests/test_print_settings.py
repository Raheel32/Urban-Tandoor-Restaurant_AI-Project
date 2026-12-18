"""Printer settings per branch (app/print_settings.py): paper, copies, auto-print, bill text, logo, kitchen stations,
and the staff page's Printing screen (docs/PRINTING.md, docs/PRINTER_SETUP.md)."""
import base64
import io
from datetime import datetime

import pytest
from PIL import Image

from app import bills as bil
from app import deals as dls
from app import orders as svc
from app import print_settings as pst
from app import tickets as tkt
from chatbot.catalog import Catalog
from chatbot.clock import PKT

T0 = datetime(2026, 12, 19, 15, 0, tzinfo=PKT)
PECHS = "UTG-KHI-001"
STATIONS = [{"name": "BBQ", "categories": ["BBQ"]}, {"name": "Counter", "categories": ["Beverages", "Desserts"]}]


def now():
    return T0


def order(db, items, **changes):
    details = dict(branch="PECHS", order_type="pickup", customer_name="Ali Khan", phone="0300 1234567", items=items,
                   now_fn=now)
    details.update(changes)
    return svc.create_order(db, **details)


def a_bbq_dish(db):
    return db.menu_items.find_one({"category": "BBQ"})["_id"]


# ------------------------------------------------------------------ the settings
def test_defaults_are_the_old_behaviour(db):
    s = pst.get(db, PECHS)
    assert s["paper_mm"] == 80 and s["kitchen_copies"] == 1 and s["stations"] == [] and s["logo"] is None
    assert not s["auto_print_kitchen"] and not s["auto_print_bill"] and s["footer"] == "Thank you! Shukriya!"


def test_save_checks_and_logs(db):
    cats = {"BBQ", "Beverages", "Desserts", "Pakistani"}
    s = pst.save(db, PECHS, {"paper_mm": 58, "kitchen_copies": 2, "auto_print_bill": True, "address": "  Shop 4,\nPECHS  ",
                             "stations": STATIONS}, by="Asif", known_categories=cats, now=T0)
    assert s["paper_mm"] == 58 and s["kitchen_copies"] == 2 and s["auto_print_bill"] and s["address"] == "Shop 4, PECHS"
    assert s["updated_by"] == "Asif" and pst.get(db, "UTG-KHI-002")["paper_mm"] == 80                  # per branch
    assert db.activity_log.find_one({"action": "print.settings"})["by"] == "Asif"
    bad = [({"paper_mm": 70}, "80 or 58"), ({"kitchen_copies": 9}, "between 1 and 3"),
           ({"stations": [{"name": "Kitchen", "categories": ["BBQ"]}]}, "main station"),
           ({"stations": [{"name": "A", "categories": ["BBQ"]}, {"name": "B", "categories": ["BBQ"]}]}, "both"),
           ({"stations": [{"name": "A", "categories": ["Sushi"]}]}, "not a menu category"),
           ({"stations": [{"name": "A", "categories": []}]}, "at least one"), ({"colour": "red"}, "Unknown")]
    for changes, words in bad:
        with pytest.raises(pst.PrintSettingsError, match=words):
            pst.save(db, PECHS, changes, by="Asif", known_categories=cats)
    assert pst.clean_stations([{"name": "", "categories": []}]) == []                                  # empty row


def test_logo_becomes_small_black_and_white(db):
    img = Image.new("RGBA", (1200, 600), (0, 0, 0, 0))
    for x in range(300, 900):
        for y in range(200, 400):
            img.putpixel((x, y), (200, 30, 30, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    logo = pst.prepare_logo(buf.getvalue())
    out = Image.open(io.BytesIO(base64.b64decode(logo["png_b64"])))
    assert out.mode == "1" and out.width <= pst.LOGO_WIDTH_PX and (logo["width"], logo["height"]) == out.size
    assert out.width / out.height == pytest.approx(3, rel=0.05)                 # empty edges cut away, shape kept
    with pytest.raises(pst.PrintSettingsError):
        pst.prepare_logo(b"not a picture")


# ------------------------------------------------------------------ tickets with the settings
def test_one_ticket_per_station_with_only_its_dishes(db):
    pst.save(db, PECHS, {"stations": STATIONS}, by="Asif")
    bbq = a_bbq_dish(db)
    o = order(db, [{"menu_id": "MENU001", "quantity": 2}, {"menu_id": bbq, "quantity": 1},
                   {"menu_id": "MENU029", "quantity": 3}])
    tickets = tkt.kitchen_tickets(db, o, now_fn=now)
    assert [t.splitlines()[0].strip() for t in tickets] == ["KITCHEN", "BBQ", "COUNTER"]
    kitchen, grill, counter = tickets
    assert "2 x Chicken Biryani" in kitchen and "Mint Margarita" not in kitchen
    assert "3 x Mint Margarita" in counter and "Chicken Biryani" not in counter
    assert "1 x" in grill and "Biryani" not in grill
    only = tkt.kitchen_tickets(db, o, station="Counter", now_fn=now)
    assert len(only) == 1 and "COUNTER" in only[0]


def test_a_deal_is_split_between_stations(db):
    pst.save(db, PECHS, {"stations": [{"name": "Counter", "categories": ["Beverages"]}]}, by="Asif")
    dls.set_status(db, Catalog(db), "DEAL002", dls.APPROVED, by="Asif")
    o = order(db, [{"deal_id": "DEAL002", "quantity": 1}])
    kitchen, counter = tkt.kitchen_tickets(db, o, now_fn=now)
    assert "Biryani Duo (part)" in kitchen and "> 2 x Chicken Biryani" in kitchen and "Soft Drink" not in kitchen
    assert "Biryani Duo (part)" in counter and "> 2 x Soft Drink Can" in counter and "Chicken Biryani" not in counter


def test_copies_and_customer_name_only(db):
    pst.save(db, PECHS, {"kitchen_copies": 2}, by="Asif")
    o = order(db, [{"menu_id": "MENU001", "quantity": 1}])
    tickets = tkt.kitchen_tickets(db, o, now_fn=now)
    assert len(tickets) == 2 and "Copy 1 of 2" in tickets[0] and "Copy 2 of 2" in tickets[1]
    assert "Customer: Ali Khan" in tickets[0]
    assert "0300" not in tickets[0] and "4567" not in tickets[0] and "+92" not in tickets[0]       # never the phone


def test_each_station_prints_its_ticket_once(db):
    pst.save(db, PECHS, {"stations": STATIONS}, by="Asif")
    o = order(db, [{"menu_id": "MENU001", "quantity": 1}, {"menu_id": "MENU029", "quantity": 1}])
    svc.change_status(db, o["order_no"], svc.CONFIRMED, now_fn=now, phone_confirmed=True)
    no = o["order_no"]
    assert [x["order_no"] for x in tkt.to_print(db, PECHS, station="Counter")] == [no]
    assert tkt.to_print(db, PECHS, station="BBQ") == []                              # nothing for the grill
    assert tkt.claim_kitchen_print(db, no, station="Counter", now_fn=now) is True
    assert tkt.claim_kitchen_print(db, no, station="Counter", now_fn=now) is False   # a second counter screen loses
    assert tkt.to_print(db, PECHS, station="Counter") == []
    assert [x["order_no"] for x in tkt.to_print(db, PECHS, station="Kitchen")] == [no]   # the kitchen still prints
    assert svc.get_order(db, no)["kitchen_printed_at"]                                 # shown as printed on the cards


def test_bill_uses_name_address_footer_and_logo(db):
    pst.save(db, PECHS, {"name": "Urban Tandoor", "address": "Shop 4, Main Shahrah-e-Faisal, PECHS Block 6, Karachi",
                         "phone": "021-111-222-333", "ntn": "1234567-8", "footer": "Visit again!", "paper_mm": 58,
                         "logo": {"png_b64": "AAAA", "width": 10, "height": 5}}, by="Asif")
    o = order(db, [{"menu_id": "MENU001", "quantity": 1}])
    bill = bil.create_bill(db, order_nos=[o["order_no"]], now_fn=now)
    item = tkt.bill_ticket(bill, settings=pst.get(db, PECHS))
    text = item["text"]
    assert text.splitlines()[0].strip() == "Urban Tandoor" and "Tel: 021-111-222-333" in text and "NTN: 1234567-8" in text
    assert "Karachi" in text and text.rstrip().endswith("Visit again!") and item["logo"] == "AAAA"
    assert max(len(line) for line in text.splitlines()) <= 32                      # the long address is wrapped
    html = tkt.page([item, "plain"], paper_mm=58)
    assert 'src="data:image/png;base64,AAAA"' in html and html.count('class="t"') == 2
    assert tkt.bill_ticket(bill).startswith("URBAN TANDOOR & GRILL".center(42))    # old call still works


# ------------------------------------------------------------------ the staff page
def test_printing_screen_saves_and_auto_prints_the_bill(monkeypatch, db):
    from tests.staffkit import open_staff_app
    at = open_staff_app(monkeypatch, db, username="asif", name="Asif", role="manager")
    at.sidebar.radio(key="view").set_value("Printing").run()
    assert not at.exception
    at.radio(key="pr_paper").set_value("58 mm")
    at.number_input(key="pr_kcopies").set_value(2)
    at.toggle(key="pr_auto_b").set_value(True)
    at.text_input(key="pr_footer").set_value("Phir aana!")
    at.button(key="pr_add_station").click().run()
    at.text_input(key="pr_st_name_0").set_value("Counter")
    at.multiselect(key="pr_st_cats_0").set_value(["Beverages"])
    at.button(key="pr_save").click().run()
    assert not at.exception
    s = pst.get(db, PECHS)
    assert s["paper_mm"] == 58 and s["kitchen_copies"] == 2 and s["auto_print_bill"] and s["footer"] == "Phir aana!"
    assert s["stations"] == [{"name": "Counter", "categories": ["Beverages"]}]
    at.button(key="pr_test_k").click().run()
    assert not at.exception and at.session_state["last_print"].endswith("4 ticket(s)")    # 2 stations x 2 copies

    from app import days as dys
    dys.start_day(db, branch="PECHS", opening_float=0)
    o = order(db, [{"menu_id": "MENU001", "quantity": 1}])
    bill = bil.create_bill(db, order_nos=[o["order_no"]])
    cashier = open_staff_app(monkeypatch, db, username="sana", name="Sana", role="cashier")
    assert "Printing" not in cashier.sidebar.radio(key="view").options
    cashier.sidebar.radio(key="view").set_value("Bills").run()
    cashier.selectbox(key="bill_pick").set_value(bill["bill_no"]).run()
    before = cashier.session_state["last_print"] if "last_print" in cashier.session_state else None
    cashier.button(key=f"{bill['bill_no']}_pay").click().run()
    assert not cashier.exception
    assert bil.get_bill(db, bill["bill_no"])["status"] == bil.PAID
    assert cashier.session_state["last_print"] != before                                 # printed by itself


def test_kitchen_screen_prints_only_its_station(monkeypatch, db):
    from tests.staffkit import open_staff_app
    pst.save(db, PECHS, {"stations": STATIONS, "auto_print_kitchen": True}, by="Asif")
    o = order(db, [{"menu_id": "MENU001", "quantity": 1}, {"menu_id": "MENU029", "quantity": 1}])
    svc.change_status(db, o["order_no"], svc.CONFIRMED, now_fn=now, phone_confirmed=True)
    at = open_staff_app(monkeypatch, db, username="chef", name="Chef Ali", role="kitchen")
    at.sidebar.radio(key="view").set_value("Kitchen display").run()
    at.selectbox(key="print_station_pick").set_value("Counter").run()
    assert not at.exception and at.toggle(key="autoprint").value is True                 # on from the settings
    printed = svc.get_order(db, o["order_no"]).get("kitchen_printed") or {}
    assert set(printed) == {"counter"}                                                    # only the counter's ticket
