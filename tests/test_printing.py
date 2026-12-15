"""Printing (app/tickets.py): the kitchen ticket (no prices, sizes / add-ons / deal parts / notes, wrapped to the paper),
80 and 58 mm, the bill, the print page, printing each new ticket only once, and the staff screens' print buttons."""
from datetime import datetime

from app import bills as bil
from app import deals as dls
from app import orders as svc
from app import tickets as tkt
from chatbot.catalog import Catalog
from chatbot.clock import PKT

T0 = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)


def now():
    return T0


def order(db, **changes):
    details = dict(branch="PECHS", order_type="pickup", customer_name="Ali Khan", phone="0300 1234567",
                   items=[{"menu_id": "MENU001", "quantity": 2, "notes": "no onion please, very spicy and extra raita"}],
                   note="Ring the bell twice", now_fn=now)
    details.update(changes)
    return svc.create_order(db, **details)


def test_the_kitchen_ticket(db):
    o = order(db)
    text = tkt.kitchen_ticket(o, now_fn=now)
    lines = text.splitlines()
    assert lines[0].strip() == "KITCHEN" and f"#{o['order_no'][-4:]}  PICKUP" in lines[1]
    assert "2 x Chicken Biryani" in text and "!! NO ONION PLEASE" in text and "NOTE: RING THE BELL TWICE" in text
    assert "PKR" not in text and "420" not in text and "840" not in text                  # no prices for the kitchen
    assert max(len(line) for line in lines) <= 42
    narrow = tkt.kitchen_ticket(o, paper_mm=58, now_fn=now)
    assert max(len(line) for line in narrow.splitlines()) <= 32
    assert tkt.kitchen_ticket(o, reprint=True, now_fn=now).startswith("*** REPRINT ***".center(42))


def test_a_deal_prints_its_parts_and_a_delivery_its_area(db):
    dls.set_status(db, Catalog(db), "DEAL002", dls.APPROVED, by="Asif")
    o = order(db, items=[{"deal_id": "DEAL002", "quantity": 2}], note=None, order_type="delivery",
              address="House 12, Street 4, Block 6, PECHS")
    text = tkt.kitchen_ticket(o, now_fn=now)
    assert "2 x Biryani Duo" in text and "> 4 x Chicken Biryani" in text and "> 4 x Soft Drink Can" in text
    assert "Area: PECHS" in text and "DELIVERY" in text


def test_the_bill_and_the_print_page(db):
    o = order(db)
    bill = bil.create_bill(db, order_nos=[o["order_no"]], now_fn=now)
    assert max(len(line) for line in tkt.bill_ticket(bill, paper_mm=58).splitlines()) <= 32
    assert "TOTAL (PKR)" in tkt.bill_ticket(bill)
    html = tkt.page([tkt.kitchen_ticket(o, now_fn=now), "second <ticket>"], paper_mm=58)
    assert "@page { size: 58mm auto" in html and "window.print()" in html and "second &lt;ticket&gt;" in html
    assert html.count('<pre class="t">') == 2 and "break-before: page" in html
    assert "window.print" not in tkt.page(["x"], auto_print=False)


def test_each_new_ticket_prints_once(db):
    first = order(db)
    svc.change_status(db, first["order_no"], svc.CONFIRMED, now_fn=now)
    assert [o["order_no"] for o in tkt.to_print(db, "UTG-KHI-001")] == [first["order_no"]]
    assert tkt.claim_kitchen_print(db, first["order_no"], now_fn=now) is True
    assert tkt.claim_kitchen_print(db, first["order_no"], now_fn=now) is False          # the second screen loses
    assert tkt.to_print(db, "UTG-KHI-001") == []


def test_the_print_buttons_and_auto_print(monkeypatch, db):
    from tests.staffkit import open_staff_app
    o = order(db)
    svc.change_status(db, o["order_no"], svc.CONFIRMED, now_fn=now)
    at = open_staff_app(monkeypatch, db, username="chef", name="Chef Ali", role="kitchen")
    at.sidebar.radio(key="view").set_value("Kitchen display").run()
    assert not at.exception
    at.toggle(key="autoprint").set_value(True).run()
    assert not at.exception and svc.get_order(db, o["order_no"])["kitchen_printed_at"]
    assert at.session_state["last_print"].endswith("1 ticket(s)")
    key = "kds_" + o["order_no"].replace("-", "_")
    at.button(key=f"{key}_print").click().run()                                         # reprint by hand
    assert not at.exception and at.session_state["last_print"].endswith("1 ticket(s)")
    cashier = open_staff_app(monkeypatch, db, username="sana", name="Sana", role="cashier")
    bill = bil.create_bill(db, order_nos=[o["order_no"]])
    cashier.sidebar.radio(key="view").set_value("Bills").run()
    cashier.selectbox(key="bill_pick").set_value(bill["bill_no"]).run()
    cashier.button(key=f"{bill['bill_no']}_print").click().run()
    assert not cashier.exception and "last_print" in cashier.session_state
