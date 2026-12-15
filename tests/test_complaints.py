"""Complaints (app/complaints.py): only about the customer's own order, within COMPLAINT_DAYS, one open at a time; staff notes;
resolving with a message and an approved credit; the credit on the next bill (once); the assistant never promises money;
alerts; the app; the staff screen."""
from datetime import datetime, timedelta

import pytest

from app import bills as bil
from app import complaints as cmp
from app import live
from app import orders as svc
from app import staff as stf
from chatbot.clock import PKT
from chatbot.tools import ToolBox
from tests.test_chat_api import PICKUP, api, chat_with_biryani, llm, new_chat  # noqa: F401  (fixtures)

PECHS = "UTG-KHI-001"
T0 = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)


def at(minutes=0):
    return lambda: T0 + timedelta(minutes=minutes)


def order(db, phone="0300 1234567", qty=2):
    return svc.create_order(db, branch="PECHS", order_type="pickup", customer_name="Ali Khan", phone=phone,
                            items=[{"menu_id": "MENU001", "quantity": qty}], now_fn=at())


def manager(db):
    stf.create_first_admin(db, username="owner", name="Raheel", pin="5791")
    stf.create_user(db, username="asif", name="Asif", role="manager", pin="2468", branch_ids=[PECHS], by="owner")
    return stf.approve(db, "discounts.approve", user=stf.get_user(db, "asif"))


# ------------------------------------------------------------------ the rules
def test_report_note_and_resolve_without_money(db):
    o = order(db)
    c = cmp.create(db, order=o, kind="late", text="Order 40 minute late aaya", now_fn=at(60))
    assert c["complaint_no"] == "CMP-2026-000001" and c["status"] == "open" and c["customer"]["phone"] == "+923001234567"
    with pytest.raises(cmp.ComplaintError, match="already an open complaint"):
        cmp.create(db, order=o, kind="quality", text="aur thanda bhi tha", now_fn=at(61))
    noted = cmp.add_note(db, c["complaint_no"], "Rider se baat ki", by="Sana", now_fn=at(70))
    assert noted["status"] == "in_progress" and noted["notes"][0]["by"] == "Sana"
    done = cmp.resolve(db, c["complaint_no"], message="Maazrat! Rider ko samjha diya.", by="Sana", now_fn=at(80))
    view = cmp.customer_view(done)
    assert view["status_label"] == "Resolved" and view["answer"] == "Maazrat! Rider ko samjha diya." and view["credit_pkr"] == 0
    assert "by" not in view and db["activity_log"].count_documents({"action": {"$regex": "^complaint."}}) == 3


def test_bad_complaints_are_refused(db):
    o = order(db)
    with pytest.raises(cmp.ComplaintError, match="Choose what went wrong"):
        cmp.create(db, order=o, kind="smell", text="something odd", now_fn=at())
    with pytest.raises(cmp.ComplaintError, match="a few words"):
        cmp.create(db, order=o, kind="late", text="late", now_fn=at())
    with pytest.raises(cmp.ComplaintError, match="up to 7 days"):
        cmp.create(db, order=o, kind="late", text="it was very late", now_fn=at(8 * 24 * 60))


def test_a_credit_needs_a_manager_and_is_used_once_on_the_next_bill(db):
    approval = manager(db)
    first = order(db)
    c = cmp.create(db, order=first, kind="wrong_item", text="Beef ki jagah chicken aaya", now_fn=at())
    with pytest.raises(cmp.ComplaintError, match="manager's approval"):
        cmp.resolve(db, c["complaint_no"], message="Maazrat, agle order par chhoot.", credit_pkr=300, by="Sana",
                    now_fn=at(5))
    done = cmp.resolve(db, c["complaint_no"], message="Maazrat, agle order par Rs 300 off.", credit_pkr=300,
                       approver=approval, by="Sana", now_fn=at(5))
    assert done["resolution"]["credit_pkr"] == 300 and done["resolution"]["credit_until"] == "2026-12-17"
    other = order(db, phone="0311 7654321", qty=1)
    assert cmp.credits_for_bill(db, bil.create_bill(db, order_nos=[other["order_no"]], now_fn=at(10)), at(10)) == []
    nxt = order(db, qty=3)                                         # the same customer orders again: 1,260
    bill = bil.create_bill(db, order_nos=[nxt["order_no"]], now_fn=at(20))
    credits = cmp.credits_for_bill(db, bill, at(20))
    assert [x["complaint_no"] for x in credits] == [c["complaint_no"]]
    paid_less = cmp.apply_credit(db, bill["bill_no"], credits[0]["_id"], by="Sana", now_fn=at(21))
    assert paid_less["discount"]["amount"] == 300 and paid_less["total"] == 960
    assert paid_less["discount"]["reason"] == f"Complaint {c['complaint_no']}" and paid_less["discount"]["approved_by"] == "Asif"
    with pytest.raises(cmp.ComplaintError, match="already used"):
        cmp.apply_credit(db, bill["bill_no"], credits[0]["_id"], by="Sana", now_fn=at(22))
    assert cmp.open_credits(db, "+923001234567", at(23)) == []


def test_a_credit_expires(db):
    approval = manager(db)
    c = cmp.create(db, order=order(db), kind="quality", text="Biryani thandi thi", now_fn=at())
    cmp.resolve(db, c["complaint_no"], message="Maazrat, agle order par chhoot.", credit_pkr=200, approver=approval,
                by="Asif", now_fn=at())
    assert cmp.open_credits(db, "+923001234567", at(31 * 24 * 60)) == []


def test_new_complaints_ring_on_the_staff_page(db):
    memory = live.new_memory(PECHS, now=T0)
    assert live.check(db, memory, watch="", bookings=False, complaints=True, now_fn=at()) == []
    c = cmp.create(db, order=order(db), kind="missing_item", text="Raita nahi tha", now_fn=at(1))
    events = live.check(db, memory, watch="", bookings=False, complaints=True, now_fn=at(1))
    assert events[0]["kind"] == "complaint" and c["complaint_no"] in events[0]["text"] and "Something missing" in events[0]["text"]


# ------------------------------------------------------------------ the assistant
def test_the_assistant_records_a_complaint_only_for_the_customers_order(db):
    o = order(db)
    tb = ToolBox(db, now_fn=at(30))
    assert "not placed from this chat" in tb.call("report_problem", {"order_no": o["order_no"], "kind": "late",
                                                                      "details": "bohat late"})["error"]
    tb.orders = [o["order_no"]]
    r = tb.call("report_problem", {"order_no": o["order_no"], "kind": "late", "details": "bohat late aaya"})
    assert r["complaint_no"] and "Do NOT promise" in r["tell_the_customer"]
    assert cmp.for_order(db, o["order_no"])["source"] == "chat"


# ------------------------------------------------------------------ the app
def test_the_app_reports_and_shows_the_answer(api, db):
    sid, _ = chat_with_biryani(api)
    review = api.post(f"/chat/{sid}/checkout/review", json=PICKUP).json()
    no = api.post(f"/chat/{sid}/checkout/place", json={"token": review["token"]}).json()["order"]["order_no"]
    tracked = api.get(f"/chat/{sid}/orders/{no}").json()
    assert tracked["complaint"] is None and tracked["complaint_kinds"]["late"].startswith("Late")
    sent = api.post(f"/chat/{sid}/orders/{no}/complaint", json={"kind": "quality", "text": "Biryani thandi thi"}).json()
    assert sent["complaint"]["status_label"] == "Received" and sent["complaint"]["kind"] == "Food quality"
    again = api.post(f"/chat/{sid}/orders/{no}/complaint", json={"kind": "late", "text": "aur late bhi"})
    assert again.status_code == 409
    stranger = new_chat(api)["sid"]
    assert api.post(f"/chat/{stranger}/orders/{no}/complaint", json={"kind": "late", "text": "not mine"}).status_code == 404
    cmp.resolve(db, sent["complaint"]["complaint_no"], message="Maazrat! Chef ko bata diya.", by="Sana")
    answer = api.get(f"/chat/{sid}/orders/{no}").json()["complaint"]
    assert answer["status"] == "resolved" and answer["answer"] == "Maazrat! Chef ko bata diya."


# ------------------------------------------------------------------ the staff screens
def test_the_complaints_screen_and_the_credit_on_the_bill(monkeypatch, db):
    from tests.staffkit import open_staff_app
    c = cmp.create(db, order=order(db), kind="late", text="40 minute late", now_fn=at(30))
    at_ = open_staff_app(monkeypatch, db, username="asif", name="Asif", role="manager")
    at_.sidebar.radio(key="view").set_value("Complaints").run()
    assert not at_.exception and c["complaint_no"] in str(at_.dataframe[0].value)
    k = f"cmp_{c['complaint_no']}"
    at_.text_area(key=f"{k}_msg").set_value("Maazrat! Agle order par Rs 250 off.")
    at_.number_input(key=f"{k}_credit").set_value(250).run()
    at_.button(key=f"{k}_go").click().run()
    assert not at_.exception and cmp.get(db, c["complaint_no"])["resolution"]["credit_pkr"] == 250
    nxt = order(db, qty=3)
    bill = bil.create_bill(db, order_nos=[nxt["order_no"]])
    at_.sidebar.radio(key="view").set_value("Bills").run()
    at_.selectbox(key="bill_pick").set_value(bill["bill_no"]).run()
    assert any("complaint credit" in i.value for i in at_.info)
    at_.button(key=f"{bill['bill_no']}_credit_{c['complaint_no']}").click().run()
    assert not at_.exception and bil.get_bill(db, bill["bill_no"])["discount"]["amount"] == 250
    cashier = open_staff_app(monkeypatch, db, username="sana", name="Sana", role="cashier")
    assert "Complaints" in cashier.sidebar.radio(key="view").options
