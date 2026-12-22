"""Start the day first (docs/BILLING.md): a cashier has one screen until the day is started and never Day Close; nobody can
accept an order before it; customers can still order."""
import pytest

from app import config
from app import days as dys
from app import orders as svc
from app import staff as stf
from tests.staffkit import go, open_staff_app, screens

PECHS = "UTG-KHI-001"


@pytest.fixture(autouse=True)
def rule_on(monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_OPEN_DAY", True)


def order(db, **kw):
    return svc.create_order(db, branch="PECHS", order_type="pickup", customer_name="Ali Khan", phone="0300 1234567",
                            items=[{"menu_id": "MENU001", "quantity": 1}], **kw)["order_no"]


def cashier(monkeypatch, db):
    return open_staff_app(monkeypatch, db, username="cash", name="Sana", role="cashier")


def test_nobody_accepts_before_the_day_is_started(db):
    no = order(db)                                                       # the customer can order
    with pytest.raises(svc.OrderError, match="Start the day first"):
        svc.change_status(db, no, svc.CONFIRMED)
    svc.change_status(db, order(db), svc.REJECTED, reason="Kitchen too busy")       # rejecting is always possible
    dys.start_day(db, branch="Gulshan-e-Iqbal", opening_float=0)         # another branch's day does not count
    with pytest.raises(svc.OrderError):
        svc.change_status(db, no, svc.CONFIRMED)
    dys.start_day(db, branch="PECHS", opening_float=5000)
    assert svc.change_status(db, no, svc.CONFIRMED)["status"] == "CONFIRMED"


def test_auto_accept_waits_for_the_day(db, monkeypatch):
    monkeypatch.setattr(config, "ORDER_AUTO_ACCEPT", True)
    monkeypatch.setattr(config, "ORDER_CALL_TO_CONFIRM", False)
    assert svc.get_order(db, order(db))["status"] == "PENDING"
    dys.start_day(db, branch="PECHS", opening_float=5000)
    assert svc.get_order(db, order(db))["status"] == "CONFIRMED"


def test_a_cashier_has_only_start_day_then_everything_but_day_close(monkeypatch, db):
    at = cashier(monkeypatch, db)
    assert not at.exception and screens(at) == ["Start Day"] and at.session_state["view"] == "Start Day"
    assert not [b for b in at.sidebar.button if (b.key or "").startswith("nav_")]
    for elsewhere in ("Home", "Bills", "Day Close"):
        assert go(at, elsewhere).session_state["view"] == "Start Day"
    at.number_input(key="day_float").set_value(3000.0)
    at.button(key="day_start").click().run()
    assert not at.exception and dys.current_day(db, PECHS)["opening_float"] == 3000
    assert {"Bills", "Riders", "Pickup & delivery"} <= set(screens(at)) and "Day Close" not in screens(at)
    assert go(at, "Day Close").session_state["view"] != "Day Close"
    dys.close_day(db, branch_id=PECHS, counted_cash=3000)                # the manager closes: back to the one screen
    assert screens(at.run()) == ["Start Day"]


def test_an_old_button_does_not_work_for_a_waiting_cashier(monkeypatch, db):
    no = order(db)
    dys.start_day(db, branch="PECHS", opening_float=0)
    svc.change_status(db, no, svc.CONFIRMED), svc.change_status(db, no, svc.READY)
    at = go(cashier(monkeypatch, db), "Pickup & delivery")
    dys.close_day(db, branch_id=PECHS, counted_cash=0)                   # closed while the cashier's page is still open
    at.button(key=f"{no}_COMPLETED").click().run()
    assert svc.get_order(db, no)["status"] == "READY" and any("Start the day first" in e.value for e in at.error)


def test_a_manager_works_but_cannot_accept(monkeypatch, db):
    no = order(db)
    at = go(open_staff_app(monkeypatch, db, username="mgr", name="Asif", role="manager"), "New orders")
    assert not at.exception and {"Reports", "Stock", "Day Close", "Bills"} <= set(screens(at))
    assert at.button(key=f"{no}_CONFIRMED").disabled and any("has not been started" in w.value for w in at.warning)
    at.button(key="new_start_day").click().run()
    assert at.session_state["view"] == "Day Close"
    at.button(key="day_start").click().run()
    at = go(at, "New orders")
    assert not at.button(key=f"{no}_CONFIRMED").disabled


def test_other_roles_are_not_held_up(monkeypatch, db):
    assert "Kitchen" in screens(open_staff_app(monkeypatch, db, username="cook", name="Ali", role="kitchen"))
    at = go(open_staff_app(monkeypatch, db, username="wait", name="Omar", role="waiter"), "New orders")
    assert "Floor" in screens(at) and not at.exception and not any(b.key == "new_start_day" for b in at.button)


def test_the_upgrade_takes_day_close_from_cashiers_once(db):
    stf.ensure_roles(db)
    db[stf.ROLES].update_one({"_id": "cashier"}, {"$pull": {"known": "day.start", "permissions": "day.start"}})
    db[stf.ROLES].update_one({"_id": "cashier"}, {"$push": {"permissions": "day.manage"}})       # as saved before
    stf.ensure_roles(db)
    assert "day.start" in stf.role_permissions(db, "cashier") and "day.manage" not in stf.role_permissions(db, "cashier")
    stf.set_role_permissions(db, "cashier", ["bills.manage", "day.manage"])                      # an admin gives it back
    stf.ensure_roles(db)
    assert "day.manage" in stf.role_permissions(db, "cashier")


def test_switched_off(db, monkeypatch):
    monkeypatch.setattr(config, "REQUIRE_OPEN_DAY", False)
    assert svc.change_status(db, order(db), svc.CONFIRMED)["status"] == "CONFIRMED"
