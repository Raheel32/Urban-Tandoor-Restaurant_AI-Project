"""Phase 9 - marketing consent (app/marketing.py, docs/MARKETING.md): only people who ticked the box get offers, they can
switch it off anywhere (Account, chat), the list is masked for staff and the full-number CSV is for managers and logged."""
import csv
import io
from datetime import datetime, timedelta

import pytest

from app import marketing as mkt
from app import orders as svc
from app import staff as stf
from chatbot.clock import PKT
from chatbot.tools import ToolBox
from tests.test_chat_api import PICKUP, api, chat_with_biryani, llm, new_chat, register  # noqa: F401  (fixtures)

T0 = datetime(2026, 12, 10, 15, 0, tzinfo=PKT)


def at(days=0):
    return lambda: T0 + timedelta(days=days)


# ------------------------------------------------------------------ the rules
def test_yes_no_and_the_proof_of_consent(db):
    assert mkt.status(db, "0300 1234567") == {"ok": False, "at": None, "source": None}      # never asked = no
    mkt.set_consent(db, "0300 1234567", False, source="account", now_fn=at())
    assert db.marketing.count_documents({}) == 0                    # a "no" from someone never on the list: nothing kept
    mkt.set_consent(db, "0300-1234567", True, source="signup", name="Ali Khan", now_fn=at())
    mkt.set_consent(db, "+92 300 1234567", True, source="checkout", now_fn=at(1))            # yes again: first date stays
    assert mkt.status(db, "03001234567") == {"ok": True, "at": T0.isoformat(), "source": "signup"}
    mkt.set_consent(db, "03001234567", False, source="chat", now_fn=at(2))
    doc = mkt.get(db, "03001234567")
    assert doc["ok"] is False and doc["name"] == "Ali Khan"
    assert [(h["ok"], h["source"]) for h in doc["history"]] == [(True, "signup"), (False, "chat")]
    acts = [a["action"] for a in db.activity_log.find().sort("at", 1)]
    assert acts.count("customer.offers_on") == 1 and acts.count("customer.offers_off") == 1
    with pytest.raises(ValueError):
        mkt.set_consent(db, "12345", True, source="signup")
    with pytest.raises(ValueError):
        mkt.set_consent(db, "03001234567", True, source="facebook")


def test_opt_out_never_reveals_anything(db):
    assert mkt.opt_out(db, "0311 0000000") is False                 # not on the list: nothing happens, nothing kept
    mkt.set_consent(db, "0311 0000000", True, source="checkout")
    assert mkt.opt_out(db, "0311 0000000") is True and mkt.status(db, "0311 0000000")["ok"] is False


# ------------------------------------------------------------------ the customer app
def test_signup_box_is_unticked_by_default(api, db):
    headers = register(api)
    assert api.get("/customer/me", headers=headers).json()["marketing"]["ok"] is False
    assert db.marketing.count_documents({}) == 0


def test_signup_with_the_box_ticked(api, db):
    r = api.post("/customer/register", json={"phone": "0321 7654321", "name": "Sara", "pin": "4826", "marketing": True})
    headers = {"Authorization": f"Bearer {r.json()['token']}"}
    me = api.get("/customer/me", headers=headers).json()
    assert me["marketing"]["ok"] is True and me["marketing"]["source"] == "signup"
    assert mkt.get(db, "03217654321")["name"] == "Sara"


def test_account_switch_on_and_off(api, db):
    headers = register(api)
    assert api.post("/customer/me/marketing", json={"ok": True}, headers=headers).json()["marketing"]["ok"] is True
    assert api.post("/customer/me/marketing", json={"ok": False}, headers=headers).json()["marketing"]["ok"] is False
    assert api.post("/customer/me/marketing", json={"ok": True}).status_code == 401                      # logged in only
    assert mkt.get(db, "03001234567")["source"] == "account"


def test_forget_me_deletes_the_consent(api, db):
    headers = register(api)
    api.post("/customer/me/marketing", json={"ok": True}, headers=headers)
    assert api.post("/customer/me/forget", json={"pin": "4826"}, headers=headers).status_code == 200
    assert mkt.get(db, "03001234567") is None


def test_checkout_box(api, db):
    sid, _ = chat_with_biryani(api)
    token = api.post(f"/chat/{sid}/checkout/review", json=PICKUP).json()["token"]
    assert api.post(f"/chat/{sid}/checkout/place", json={"token": token, "marketing": True}).status_code == 200
    phone = db.orders.find_one()["customer"]["phone"]
    assert mkt.status(db, phone)["ok"] is True and mkt.status(db, phone)["source"] == "checkout"


def test_checkout_without_the_box_adds_nobody(api, db):
    sid, _ = chat_with_biryani(api)
    token = api.post(f"/chat/{sid}/checkout/review", json=PICKUP).json()["token"]
    assert api.post(f"/chat/{sid}/checkout/place", json={"token": token}).status_code == 200
    assert db.marketing.count_documents({}) == 0


# ------------------------------------------------------------------ the chat: "offers band karo"
def test_chat_tool_switches_offers_off(db):
    mkt.set_consent(db, "0300 1234567", True, source="signup")
    tb = ToolBox(db)
    assert "error" in tb.call("stop_offers")                         # not logged in, no number: ask for it
    out = tb.call("stop_offers", {"phone": "0300 1234567"})
    assert out["done"] and "+92 3** *** 4567" in out["tell_the_customer"]
    assert mkt.status(db, "03001234567")["ok"] is False
    # the same answer for a number that was never on the list (nobody learns who is a customer)
    assert tb.call("stop_offers", {"phone": "0333 9999999"})["done"] is True
    assert mkt.get(db, "03339999999") is None


def test_chat_tool_uses_the_logged_in_account(db):
    mkt.set_consent(db, "0300 1234567", True, source="signup")
    tb = ToolBox(db)
    tb.account = {"_id": "+923001234567", "name": "Ali"}
    tb.call("stop_offers", {"phone": "0321 0000000"})                     # a logged-in customer can only switch off their own
    assert mkt.status(db, "03001234567")["ok"] is False


def test_the_tool_only_switches_off():
    from chatbot.tools import TOOL_SPECS
    spec = next(t for t in TOOL_SPECS if t["name"] == "stop_offers")
    assert "never use it to sign anyone up" in spec["description"]
    assert set(spec["parameters"]["properties"]) == {"phone"}


# ------------------------------------------------------------------ staff: the Leads list and the CSV
def order(db, phone, branch="PECHS", days=0):
    return svc.create_order(db, branch=branch, order_type="pickup", customer_name="Ali Khan", phone=phone,
                            items=[{"menu_id": "MENU001", "quantity": 2}], now_fn=at(days))


def test_leads_filters_and_masked_numbers(db):
    mkt.set_consent(db, "0300 1111111", True, source="signup", name="Ali", now_fn=at(0))
    mkt.set_consent(db, "0300 2222222", True, source="checkout", name="Sara", now_fn=at(5))
    mkt.set_consent(db, "0300 3333333", True, source="account", name="Bilal", now_fn=at(1))
    mkt.set_consent(db, "0300 3333333", False, source="chat", now_fn=at(6))
    order(db, "0300 1111111", days=-60)
    order(db, "0300 2222222", days=5)
    yes = mkt.leads(db, now_fn=at(10))
    assert [r["name"] for r in yes] == ["Sara", "Ali"]                            # newest change first, only yes
    assert yes[0]["phone_masked"] == "+92 3** *** 2222" and yes[0]["orders"] == 1
    assert [r["name"] for r in mkt.leads(db, consent="no")] == ["Bilal"]
    assert len(mkt.leads(db, consent="all")) == 3
    assert [r["name"] for r in mkt.leads(db, source="signup")] == ["Ali"]
    assert [r["name"] for r in mkt.leads(db, ordered_within_days=30, now_fn=at(10))] == ["Sara"]
    pechs = db.orders.find_one()["branch_id"]
    assert {r["name"] for r in mkt.leads(db, branch_id=pechs)} == {"Ali", "Sara"}
    assert [r["name"] for r in mkt.leads(db, since=(T0 + timedelta(days=3)).date().isoformat())] == ["Sara"]
    assert mkt.counts(db) == {"yes": 2, "no": 1}


def test_csv_has_only_yes_full_numbers_and_no_formulas(db):
    mkt.set_consent(db, "0300 1111111", True, source="signup", name="=HYPERLINK(\"x\")")
    mkt.set_consent(db, "0300 3333333", True, source="account", name="Bilal")
    mkt.set_consent(db, "0300 3333333", False, source="chat")
    rows = list(csv.reader(io.StringIO(mkt.export_csv(db, mkt.leads(db, consent="all")))))
    assert rows[0] == ["name", "phone", "offers_since", "how", "orders", "last_order", "last_branch"]
    assert len(rows) == 2 and rows[1][1] == "+923001111111" and rows[1][0].startswith("'=")
    mkt.log_export(db, mkt.leads(db), by="Asif", filters="yes")
    log = db.activity_log.find_one({"action": "leads.exported"})
    assert log["by"] == "Asif" and log["ref"] == "1 numbers"


def test_only_managers_may_download(db):
    stf.create_first_admin(db, username="owner", name="Raheel", pin="5791")
    for role in ("manager", "admin"):
        assert {"leads.view", "leads.export"} <= set(stf.role_permissions(db, role))
    for role in ("cashier", "host", "waiter", "kitchen"):
        assert not {"leads.view", "leads.export"} & set(stf.role_permissions(db, role))


def test_leads_screen(monkeypatch, db):
    from tests.staffkit import open_staff_app
    mkt.set_consent(db, "0300 1111111", True, source="signup", name="Ali")
    at_ = open_staff_app(monkeypatch, db, username="asif", name="Asif", role="manager")
    at_.sidebar.radio(key="view").set_value("Leads").run()
    assert not at_.exception
    table = str(at_.dataframe[0].value)
    assert "Ali" in table and "+92 3** *** 1111" in table and "+923001111111" not in table
    cashier = open_staff_app(monkeypatch, db, username="sana", name="Sana", role="cashier")
    assert "Leads" not in cashier.sidebar.radio(key="view").options
