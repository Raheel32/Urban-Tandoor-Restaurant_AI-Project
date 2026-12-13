"""The bill / receipt in the customer app: appears when staff make the bill, turns "Paid", hides staff-only details,
and is only shown to the customer whose order it is."""
import pytest

from app import bills as bil
from app import days as dys
from tests.test_chat_api import PICKUP, api, chat_with_biryani, llm, register  # noqa: F401  (fixtures)


def place(api, headers=None):
    sid, _ = chat_with_biryani(api, headers)
    body = {"order_type": "pickup"} if headers else PICKUP
    token = api.post(f"/chat/{sid}/checkout/review", json=body, headers=headers or {}).json()["token"]
    order = api.post(f"/chat/{sid}/checkout/place", json={"token": token}, headers=headers or {}).json()["order"]
    return sid, order["order_no"]


def test_the_receipt_appears_when_the_bill_is_made_and_turns_paid(api, db):
    sid, no = place(api)
    assert api.get(f"/chat/{sid}/orders/{no}").json()["bill"] is None
    r = api.get(f"/chat/{sid}/orders/{no}/receipt")
    assert r.status_code == 404 and "not been made yet" in r.json()["detail"]

    bill = bil.create_bill(db, order_nos=[no], by="Sana")
    summary = api.get(f"/chat/{sid}/orders/{no}").json()["bill"]
    assert summary == {"bill_no": bill["bill_no"], "status": "UNPAID", "status_label": "Unpaid", "total_pkr": 840,
                       "balance_pkr": 840, "orders": 1}
    unpaid = api.get(f"/chat/{sid}/orders/{no}/receipt").json()
    assert unpaid["status_label"] == "Unpaid" and unpaid["balance_pkr"] == 840 and unpaid["payments"] == []
    assert unpaid["lines"] == [{"qty": 2, "item": "Chicken Biryani", "size": unpaid["lines"][0]["size"], "add_ons": [],
                                "line_total_pkr": 840}]
    assert "Tax not included" not in unpaid["text"] and "BALANCE DUE" in unpaid["text"]

    bil.apply_discount(db, bill["bill_no"], kind="amount", value=40, reason="Complaint about wait", approved_by="Asif")
    dys.start_day(db, branch="PECHS", opening_float=5000, by="Sana")
    bil.record_payment(db, bill["bill_no"], method="cash", received=1000, tip=50, by="Sana")
    paid = api.get(f"/chat/{sid}/orders/{no}/receipt").json()
    assert paid["status"] == "PAID" and paid["total_pkr"] == 800 and paid["balance_pkr"] == 0 and paid["paid_at"]
    assert paid["discount_pkr"] == 40
    assert paid["payments"] == [{"method": "Cash", "amount_pkr": 800, "tip_pkr": 50, "change_pkr": 150,
                                 "at": paid["payments"][0]["at"]}]
    everything = str(paid)
    assert "Complaint" not in everything and "Sana" not in everything and "Asif" not in everything   # staff-only
    assert api.get(f"/chat/{sid}/orders/{no}").json()["bill"]["status_label"] == "Paid"


def test_only_the_customer_sees_their_receipt(api, db):
    sid, no = place(api)
    bil.create_bill(db, order_nos=[no], by="Sana")
    other = api.post("/chat/session", json={}).json()["sid"]
    assert api.get(f"/chat/{other}/orders/{no}/receipt").status_code == 404


def test_a_table_bill_with_someone_elses_order_is_not_shown(api, db):
    sid, mine = place(api)
    _, theirs = place(api)
    bil.create_bill(db, order_nos=[mine, theirs], by="Sana")
    r = api.get(f"/chat/{sid}/orders/{mine}/receipt")
    assert r.status_code == 403 and "ask the restaurant" in r.json()["detail"]
    assert api.get(f"/chat/{sid}/orders/{mine}").json()["bill"]["orders"] == 2


def test_a_voided_bill_disappears(api, db):
    sid, no = place(api)
    bill = bil.create_bill(db, order_nos=[no], by="Sana")
    bil.void_bill(db, bill["bill_no"], reason="Wrong order billed", approved_by="Asif")
    assert api.get(f"/chat/{sid}/orders/{no}").json()["bill"] is None
    assert api.get(f"/chat/{sid}/orders/{no}/receipt").status_code == 404


def test_logged_in_customers_find_receipts_in_their_account(api, db):
    headers = register(api)
    _, no = place(api, headers)
    bil.create_bill(db, order_nos=[no], by="Sana")
    me = api.get("/customer/me", headers=headers).json()
    assert me["orders"][0]["bill"]["status"] == "UNPAID"
    fresh = api.post("/chat/session", json={}, headers=headers).json()["sid"]           # another chat, same account
    assert api.get(f"/chat/{fresh}/orders/{no}/receipt", headers=headers).json()["bill_no"]


@pytest.mark.parametrize("for_customer, has", [(True, False), (False, True)])
def test_receipt_text_for_the_customer_leaves_out_staff_notes(db, api, for_customer, has):
    sid, no = place(api)
    bill = bil.create_bill(db, order_nos=[no], by="Sana")
    bil.apply_discount(db, bill["bill_no"], kind="amount", value=40, reason="Staff meal", approved_by="Asif")
    text = bil.receipt_text(bil.get_bill(db, bill["bill_no"]), for_customer=for_customer)
    assert ("Staff meal" in text) is has and ("Tax not included" in text) is has and "Discount" in text
