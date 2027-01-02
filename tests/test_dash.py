"""The staff dashboard's API (app/routers/dash.py): every screen answers, buttons follow the same rules as before, and nobody
reaches a branch, a screen or a button their role does not allow."""
import re
from pathlib import Path

import pytest

from app import bills as bil, days as dys, orders as svc
from app.dashboard.actions import ACTIONS
from app.dashboard.screens import SCREENS
from tests.staffkit import PIN, make_user

PECHS, GULSHAN = "UTG-KHI-001", "UTG-KHI-002"


class As:
    """A logged-in person: get("kitchen"), do("order.status", ...)."""

    def __init__(self, client, db, role, branch_ids=None, branch=PECHS):
        make_user(db, username=role, name=f"Test {role.title()}", role=role, branch_ids=branch_ids)
        token = client.post("/auth/login", json={"username": role, "pin": PIN}).json()["token"]
        self.client, self.branch, self.h = client, branch, {"Authorization": f"Bearer {token}"}

    def get(self, name, branch=None, **params):
        return self.client.get(f"/dash/{branch or self.branch}/screen/{name}", params=params, headers=self.h)

    def do(self, name, branch=None, **body):
        return self.client.post(f"/dash/{branch or self.branch}/do/{name}", json=body, headers=self.h)

    def pulse(self, memory=None):
        return self.client.post(f"/dash/{self.branch}/pulse", json={"memory": memory}, headers=self.h).json()


@pytest.fixture()
def admin(client, db):
    return As(client, db, "admin")


def place(db, branch=PECHS, **kw):
    kw = {"order_type": "pickup", "customer_name": "Ali Khan", "phone": "03001234567",
          "items": [{"menu_id": "MENU001", "quantity": 1}], **kw}
    return svc.create_order(db, branch=branch, **kw)["order_no"]


def test_login_is_needed(client, db, admin):
    assert client.get("/dash").status_code == 401
    assert client.get(f"/dash/{PECHS}/screen/home").status_code == 401
    assert client.post(f"/dash/{PECHS}/do/day.start", json={}).status_code == 401
    me = client.get("/dash", headers=admin.h).json()
    assert me["user"]["role"] == "admin" and len(me["branches"]) == 2


def test_every_screen_answers(db, admin):
    place(db)
    admin.do("day.start", opening_float=5000)
    for name in SCREENS:
        params = {"party": 2} if name == "tables" else {}
        if name in ("bill", "bill-share"):
            params = {"bill_no": admin.do("bill.create", order_no=place(db, phone=f"0311123456{len(name)}"[:11])).json()["bill_no"]}
        if name == "customer":
            db["customers"].insert_one({"_id": "+923001234567", "name": "Ali Khan", "addresses": []})
            params = {"phone": "+923001234567"}
        r = admin.get(name, **params)
        assert r.status_code == 200, (name, r.text)


def test_every_button_has_a_permission_or_checks_it_itself():
    assert {n for n, (_, p) in ACTIONS.items() if not p} == {"order.status", "booking.status",
                                                               "attendance.in", "attendance.out"}     # only for the person who is logged in
    assert [n for n, (_, p) in SCREENS.items() if not p] == ["home"]


def test_an_order_from_new_to_paid(db, admin):
    no = place(db)
    admin.do("day.start", opening_float=5000)
    assert admin.get("home").json()["new"]["count"] == 1
    card = admin.get("new-orders").json()["orders"][0]
    assert card["no"] == no and "session_id" not in card
    called = {"called": True} if card["call_reasons"] else {}
    assert admin.do("order.status", order_no=no, status="CONFIRMED", **called).status_code == 200
    assert "<pre" in admin.do("order.print", order_no=no).json()["print"]["html"]
    assert admin.do("order.status", order_no=no, status="READY").status_code == 200
    assert admin.do("order.status", order_no=no, status="COMPLETED").status_code == 200
    bill_no = admin.do("bill.create", order_no=no).json()["bill_no"]
    total = admin.get("bill", bill_no=bill_no).json()["balance"]
    r = admin.do("bill.pay", bill_no=bill_no, method="cash", amount=total, received=total + 80).json()
    assert r["paid"] and "Change: PKR 80" in r["message"]


def test_the_cash_count_is_blind(db, admin):
    admin.do("day.start", opening_float=5000)
    d = admin.get("day").json()
    assert d["count"] is None
    assert "cash" not in d["totals"] and "net_sales" not in d["totals"] and "expected" not in str(d["totals"])
    c = admin.get("day", counted=4900).json()["count"]
    assert c["expected"] == 5000 and c["difference"] == -100 and c["note_needed"]
    assert admin.do("day.close", counted=4900, float_left=4900).status_code != 200           # a difference needs a note
    assert admin.do("day.close", counted=4900, float_left=4900, note="short change").status_code == 200


def test_the_stock_count_is_blind_for_the_person_counting(client, db, admin):
    cook = As(client, db, "kitchen")
    if cook.get("stock-count").status_code == 403:
        pytest.skip("the kitchen role may not count")
    assert cook.do("count.start").status_code == 200
    seen = cook.get("stock-count").json()
    assert seen["review"] is None and "expected" not in str(seen["count"])
    assert admin.get("stock-count").json()["review"] is not None


def test_a_waiter_cannot_use_what_the_role_does_not_allow(client, db, admin):
    waiter = As(client, db, "waiter")
    for screen in ("staff", "day", "reports", "leads", "activity"):
        assert waiter.get(screen).status_code == 403, screen
    for button in ("staff.add", "day.close", "loyalty.on", "leads.export", "zone.import"):
        assert waiter.do(button).status_code == 403, button
    no = place(db)
    assert waiter.do("order.status", order_no=no, status="CONFIRMED", called=True).status_code == 403      # the cashier and Customer Care accept
    assert waiter.do("order.status", order_no=no, status="READY").status_code == 403                       # only the kitchen


def test_one_branch_cannot_touch_the_other(client, db, admin):
    boss = As(client, db, "manager", branch_ids=[PECHS])
    other = place(db, branch=GULSHAN)
    assert boss.get("home", branch=GULSHAN).status_code == 403
    assert boss.do("order.status", order_no=other, status="CONFIRMED", called=True).status_code == 404
    dys.start_day(db, branch=GULSHAN, opening_float=0)
    bill_no = bil.create_bill(db, order_nos=[other])["bill_no"]
    assert boss.get("bill", bill_no=bill_no).status_code == 404
    assert boss.do("bill.void", bill_no=bill_no, reason="Other").status_code == 404
    assert boss.get("reports", scope="all").status_code == 403
    assert boss.do("zone.import", text="x").status_code == 403
    assert svc.get_order(db, other)["status"] == "PENDING"


def test_a_cashier_starts_the_day_first(client, db, admin, monkeypatch):
    from app import config
    monkeypatch.setattr(config, "REQUIRE_OPEN_DAY", True)
    cashier = As(client, db, "cashier", branch_ids=[PECHS])
    assert cashier.pulse()["start_day_first"] is True
    assert cashier.get("bills").status_code == 409
    assert cashier.do("day.start", opening_float=3000).status_code == 200
    assert cashier.get("bills").status_code == 200 and cashier.pulse()["start_day_first"] is False


def test_a_discount_needs_a_manager(client, db, admin):
    cashier = As(client, db, "cashier")
    cashier.do("day.start", opening_float=0)
    bill_no = cashier.do("bill.create", order_no=place(db)).json()["bill_no"]
    ask = {"bill_no": bill_no, "kind": "percent", "value": 10, "reason": "Regular guest"}
    assert cashier.do("bill.discount", **ask).status_code == 409
    assert cashier.do("bill.discount", **ask, manager="admin", manager_pin="9999").status_code == 409
    assert cashier.do("bill.discount", **ask, manager="admin", manager_pin=PIN).status_code == 200


def test_a_new_order_rings_once(db, admin):
    first = admin.pulse()
    assert first["events"] == []                                  # the first look only remembers
    place(db)
    second = admin.pulse(first["memory"])
    assert [e["kind"] for e in second["events"]] == ["order"] and second["badges"]["new-orders"] == 1
    assert admin.pulse(second["memory"])["events"] == []
    assert admin.pulse({"orders": "nonsense", "branch": PECHS})["events"] == []


def test_a_wrong_form_is_explained_not_a_crash(db, admin):
    for name, body in (("rider.hand_in", {"counted": "abc"}), ("order.status", {}), ("nothing.here", {}),
                       ("stock.waste", {"quantity": "x"}), ("bill.points", {"bill_no": None}), ("printing.logo", {"image": "zz"})):
        assert 400 <= admin.do(name, **body).status_code < 500, name


def test_the_react_app_only_uses_names_that_exist():
    src = Path(__file__).parent.parent / "staff" / "src"
    text = "\n".join(p.read_text(encoding="utf-8") for p in src.rglob("*.ts*"))
    used = set(re.findall(r'\b(?:act|run|send)\(\s*"([a-z]+(?:\.[a-z_]+)?)"', text))
    assert used and used <= set(ACTIONS), used - set(ACTIONS)
    screens = set(re.findall(r'useScreen(?:<[^(]*>)?\(\s*"([a-z-]+)"', text))
    assert screens and screens <= set(SCREENS), screens - set(SCREENS)
