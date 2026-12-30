"""Phase 4: staff accounts, roles, approvals, the activity log, reports, the /auth /staff /activity /reports API and screens."""
from tests.staffkit import go, header, screens, title
from datetime import datetime, timedelta

import pytest

from app import activity
from app import bills as bil
from app import config
from app import days as dys
from app import orders as svc
from app import reports as rpt
from app import reservations as rsv
from app import staff as stf
from app.money import ApprovalError
from chatbot.clock import PKT
from tests.staffkit import PIN, make_user, open_staff_app

PECHS, GULSHAN = "UTG-KHI-001", "UTG-KHI-002"
T0 = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)


def now():
    return T0


def order(db, **changes):
    details = dict(branch="PECHS", order_type="pickup", customer_name="Ali Khan", phone="0300 1234567",
                   items=[{"menu_id": "MENU001", "quantity": 2}])                  # 2 x 420 = 840
    details.update(changes)
    return svc.create_order(db, now_fn=now, **details)


@pytest.fixture()
def team(db):
    """An admin, a manager, a cashier and a kitchen account."""
    return {"admin": make_user(db, "owner", "Raheel", "admin"),
            "manager": make_user(db, "asif", "Asif Ali", "manager"),
            "cashier": make_user(db, "sana", "Sana Khan", "cashier"),
            "kitchen": make_user(db, "imran", "Imran Chef", "kitchen")}


# ------------------------------------------------------------------ accounts and PINs
def test_pins_are_stored_as_salted_hashes_never_as_text(db):
    make_user(db, "sana", "Sana Khan", "cashier", pin="5791")
    make_user(db, "ali", "Ali Raza", "waiter", pin="5791")
    a, b = db.staff_users.find_one({"_id": "sana"}), db.staff_users.find_one({"_id": "ali"})
    assert "5791" not in str(a) and a["pin_hash"] != b["pin_hash"]                    # same PIN, different salts
    assert stf.login(db, "SANA ", "5791")["name"] == "Sana Khan"                       # username is not case sensitive


@pytest.mark.parametrize("kwargs, message", [
    ({"username": "x"}, "3-30 characters"),
    ({"username": "9lives"}, "starting with a letter"),
    ({"pin": "12"}, "at least 4"),
    ({"pin": "1111"}, "too easy"),
    ({"pin": "1234"}, "too easy"),
    ({"pin": "sana.k"}, "same as the username"),
    ({"role": "boss"}, "Unknown role"),
    ({"name": "A"}, "name"),
    ({"branch_ids": ["NOPE"]}, "Unknown branch"),
])
def test_new_accounts_are_checked(db, kwargs, message):
    details = {"username": "sana.k", "name": "Sana Khan", "role": "cashier", "pin": "5791", **kwargs}
    with pytest.raises(stf.StaffError, match=message):
        stf.create_user(db, **details)


def test_usernames_and_active_names_are_unique(db, team):
    with pytest.raises(stf.StaffError, match="taken"):
        stf.create_user(db, username="sana", name="Another Sana", role="waiter", pin="5791")
    with pytest.raises(stf.StaffError, match="already called"):
        stf.create_user(db, username="sana2", name="sana khan", role="waiter", pin="5791")


def test_first_admin_only_while_there_are_no_accounts(db):
    assert not stf.logins_on(db)
    stf.create_first_admin(db, username="owner", name="Raheel", pin="5791")
    assert stf.logins_on(db) and stf.get_user(db, "owner")["role"] == "admin"
    with pytest.raises(stf.StaffError, match="already exist"):
        stf.create_first_admin(db, username="hacker", name="Someone", pin="5791")


def test_five_wrong_pins_lock_the_account_and_a_reset_unlocks_it(db, team):
    for i in range(config.STAFF_MAX_FAILED_LOGINS - 1):
        with pytest.raises(stf.StaffError, match="Wrong username or PIN") as exc:
            stf.login(db, "sana", "0000", now_fn=now)
        assert exc.value.status == 401
    with pytest.raises(stf.StaffError, match="locked for 15 minutes") as locked:
        stf.login(db, "sana", "0000", now_fn=now)
    assert locked.value.status == 423
    with pytest.raises(stf.StaffError, match="locked until 15:15"):                     # even the right PIN waits
        stf.login(db, "sana", PIN, now_fn=lambda: T0 + timedelta(minutes=5))
    assert stf.login(db, "sana", PIN, now_fn=lambda: T0 + timedelta(minutes=16))["name"] == "Sana Khan"
    for _ in range(config.STAFF_MAX_FAILED_LOGINS):
        with pytest.raises(stf.StaffError):
            stf.login(db, "sana", "0000", now_fn=now)
    stf.set_pin(db, "sana", "8642", by="Raheel")                                        # an admin's reset unlocks
    assert stf.login(db, "sana", "8642")["username"] == "sana"
    failed = activity.search(db, action="staff.login_failed")
    assert failed and any(r["detail"] == "account locked" for r in failed)


def test_unknown_and_switched_off_accounts_cannot_log_in(db, team):
    with pytest.raises(stf.StaffError, match="Wrong username or PIN"):
        stf.login(db, "nobody", PIN)
    stf.update_user(db, "sana", active=False, by="Raheel")
    with pytest.raises(stf.StaffError, match="Wrong username or PIN"):
        stf.login(db, "sana", PIN)


def test_changing_your_own_pin_needs_the_old_one(db, team):
    with pytest.raises(stf.StaffError, match="current PIN"):
        stf.set_pin(db, "sana", "8642", old_pin="0000")
    stf.set_pin(db, "sana", "8642", old_pin=PIN, by="Sana Khan")
    assert stf.login(db, "sana", "8642")
    assert activity.search(db, action="staff.pin_changed")[0]["ref"] == "sana"


def test_the_last_admin_cannot_be_demoted_or_switched_off(db, team):
    with pytest.raises(stf.StaffError, match="last active admin"):
        stf.update_user(db, "owner", role="manager")
    with pytest.raises(stf.StaffError, match="last active admin"):
        stf.update_user(db, "owner", active=False)
    stf.update_user(db, "asif", role="admin")
    assert stf.update_user(db, "owner", role="manager")["role"] == "manager"


# ------------------------------------------------------------------ roles and permissions
def test_default_roles(db, team):
    stf.ensure_roles(db)
    assert stf.can(db, team["admin"], "staff.manage")
    assert stf.can(db, team["manager"], "voids.approve") and not stf.can(db, team["manager"], "staff.manage")
    assert stf.can(db, team["cashier"], "bills.manage") and not stf.can(db, team["cashier"], "discounts.approve")
    assert stf.can(db, team["kitchen"], "kitchen.update") and not stf.can(db, team["kitchen"], "bills.manage")
    assert stf.order_status_permission("PENDING", "CONFIRMED") == "orders.accept"
    assert stf.order_status_permission("READY", "CONFIRMED") == "kitchen.update"        # the kitchen's Undo


def test_admins_can_change_a_role_but_never_reduce_admin(db, team):
    stf.set_role_permissions(db, "cashier", ["bills.manage", "day.manage", "discounts.approve"], by="Raheel")
    assert stf.can(db, team["cashier"], "discounts.approve") and not stf.can(db, team["cashier"], "orders.view")
    with pytest.raises(stf.StaffError, match="always has every permission"):
        stf.set_role_permissions(db, "admin", [])
    with pytest.raises(stf.StaffError, match="Unknown permission"):
        stf.set_role_permissions(db, "waiter", ["fly"])
    log_row = activity.search(db, action="staff.role_changed")[0]
    assert log_row["ref"] == "cashier" and "+discounts.approve" in log_row["detail"] and "-orders.view" in log_row["detail"]


def test_branch_limits(db):
    gulshan_only = make_user(db, "zara", "Zara Gul", "waiter", branch_ids=[GULSHAN])
    assert stf.can(db, gulshan_only, "bills.manage", GULSHAN)
    assert not stf.can(db, gulshan_only, "bills.manage", PECHS)
    with pytest.raises(stf.StaffError, match="not set up for this branch"):
        stf.require(db, gulshan_only, "bills.manage", PECHS)


# ------------------------------------------------------------------ approvals
def test_approval_by_being_a_manager_or_by_a_managers_pin(db, team):
    mine = stf.approve(db, "voids.approve", user=team["manager"])
    assert isinstance(mine, stf.Approval) and mine.name == "Asif Ali"
    with pytest.raises(ApprovalError, match="username and PIN"):
        stf.approve(db, "voids.approve", user=team["cashier"])
    with pytest.raises(ApprovalError, match="Wrong username or PIN"):
        stf.approve(db, "voids.approve", user=team["cashier"], username="asif", pin="0000")
    with pytest.raises(ApprovalError, match="is not allowed"):                          # a colleague's PIN is not enough
        stf.approve(db, "voids.approve", user=team["cashier"], username="imran", pin=PIN)
    by_pin = stf.approve(db, "voids.approve", user=team["cashier"], username="asif", pin=PIN)
    assert by_pin.username == "asif"
    assert activity.search(db, action="staff.approval_failed")[0]["ref"] == "asif"     # wrong PINs are logged and counted


def test_once_logins_exist_a_typed_name_is_not_an_approval(db, team):
    dys.start_day(db, branch="PECHS", opening_float=0, now_fn=now)
    no = bil.create_bill(db, order_nos=[order(db)["order_no"]], now_fn=now)["bill_no"]
    with pytest.raises(bil.BillError, match="manager's approval") as exc:
        bil.apply_discount(db, no, kind="percent", value=10, reason="Regular guest", approved_by="Asif")
    assert exc.value.status == 403
    with pytest.raises(bil.BillError, match="something else"):                          # an approval is for ONE purpose
        bil.apply_discount(db, no, kind="percent", value=10, reason="Regular guest",
                           approved_by=stf.approve(db, "voids.approve", user=team["manager"]))
    ok = bil.apply_discount(db, no, kind="percent", value=10, reason="Regular guest", by="Sana Khan",
                            approved_by=stf.approve(db, "discounts.approve", user=team["cashier"], username="asif", pin=PIN))
    assert ok["discount"]["approved_by"] == "Asif Ali" and ok["discount"]["approved_by_user"] == "asif"
    with pytest.raises(dys.DayError, match="manager's approval"):
        dys.add_cash_move(db, branch_id=PECHS, kind="OUT", amount=10, reason="Ice", approved_by="Asif")


# ------------------------------------------------------------------ activity log
def test_every_change_is_logged_from_the_service_layer(db):
    no = order(db)["order_no"]
    svc.change_status(db, no, "CONFIRMED", by="Ali Raza", now_fn=now)
    dys.start_day(db, branch="PECHS", opening_float=1000, by="Sana Khan", now_fn=now)
    bill = bil.create_bill(db, order_nos=[no], by="Sana Khan", now_fn=now)
    bil.record_payment(db, bill["bill_no"], method="card", tip=50, by="Sana Khan", now_fn=now)
    dys.close_day(db, branch_id=PECHS, counted_cash=1000, by="Sana Khan", now_fn=now)
    res = rsv.seat_walk_in(db, branch="PECHS", party_size=2, by="Ali Raza", now_fn=now)
    rows = activity.search(db, date_from="2026-11-17", date_to="2026-11-17")
    actions = [r["action"] for r in reversed(rows)]
    assert actions == ["order.placed", "order.status", "day.started", "bill.created", "bill.payment", "day.closed",
                       "reservation.walk_in"]
    pay = next(r for r in rows if r["action"] == "bill.payment")
    assert pay["by"] == "Sana Khan" and pay["detail"] == "Card PKR 840 + tip 50 (paid in full)" and pay["branch_id"] == PECHS
    assert activity.search(db, ref=res["reservation_no"])[0]["what"] == "Walk-in seated"
    assert activity.search(db, by="sana", action="bill.")[0]["action"] == "bill.payment"
    assert activity.search(db, date_from="2026-11-18") == []


def test_a_broken_log_never_breaks_the_real_change(db, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(db["activity_log"], "insert_one", boom)
    assert order(db)["status"] == "PENDING"


# ------------------------------------------------------------------ reports
@pytest.fixture()
def busy_day(db):
    """One day of trade: a cash sale with a tip, a card sale with a 10% discount, a voided (refunded) bill, a rejected
    order, a booking that was a no-show, a walk-in; then Day Close."""
    t = lambda m: (lambda: T0 + timedelta(minutes=m))                                   # noqa: E731
    dys.start_day(db, branch="PECHS", opening_float=5000, by="Sana Khan", now_fn=now)
    a = order(db)["order_no"]
    svc.change_status(db, a, "CONFIRMED", by="Ali", now_fn=t(2))
    svc.change_status(db, a, "READY", by="Imran", now_fn=t(22))
    svc.change_status(db, a, "COMPLETED", by="Ali", now_fn=t(25))
    b1 = bil.create_bill(db, order_nos=[a], by="Sana Khan", now_fn=t(26))["bill_no"]
    bil.record_payment(db, b1, method="cash", tip=60, by="Sana Khan", now_fn=t(27))         # 840 + 60
    b = order(db, items=[{"menu_id": "MENU001", "quantity": 1}])["order_no"]               # 420
    b2 = bil.create_bill(db, order_nos=[b], now_fn=t(30))["bill_no"]
    bil.apply_discount(db, b2, kind="percent", value=10, reason="Regular guest", approved_by="Asif Ali", now_fn=t(31))
    bil.record_payment(db, b2, method="card", by="Ali Raza", now_fn=t(32))                   # 378
    c = order(db)["order_no"]
    b3 = bil.create_bill(db, order_nos=[c], now_fn=t(33))["bill_no"]
    bil.record_payment(db, b3, method="online", by="Ali Raza", now_fn=t(34))                 # 840 ...
    bil.void_bill(db, b3, reason="Wrong order billed", approved_by="Asif Ali", by="Sana Khan", now_fn=t(35))  # ... refunded
    d = order(db)["order_no"]
    svc.change_status(db, d, "REJECTED", reason="Kitchen too busy", by="Ali", now_fn=t(36))
    rsv.create_reservation(db, branch="PECHS", date="2026-11-17", time="16:00", party_size=4, guest_name="Late Guest",
                           phone="03001112222", staff=True, by="Host", now_fn=now)
    rsv.expire_no_shows(db, now_fn=lambda: T0 + timedelta(hours=2))
    rsv.seat_walk_in(db, branch="PECHS", party_size=3, by="Host", now_fn=lambda: T0 + timedelta(hours=2))
    dys.close_day(db, branch_id=PECHS, counted_cash=5900, by="Sana Khan", now_fn=t(200))
    return {"cash_bill": b1, "card_bill": b2, "void_bill": b3}


def test_sales_report_matches_day_close(db, busy_day):
    r = rpt.sales(db, branch_id=PECHS, date_from="2026-11-17", date_to="2026-11-17", now_fn=now)
    day = r["rows"][0]
    assert day == {"date": "2026-11-17", "bills_paid": 2, "cash": 840, "card": 378, "online": 840, "foodpanda": 0, "gift": 0, "refunds": 840,
                   "net_sales": 1218, "tips": 60, "discounts": 42, "points": 0}
    closed = db.day_sessions.find_one()
    assert closed["totals"]["net_sales"] == day["net_sales"] and closed["totals"]["tips"] == day["tips"]
    assert r["totals"]["average_bill"] == 609 and r["totals"]["best_day"] == "2026-11-17"
    other_branch = rpt.sales(db, branch_id=GULSHAN, date_from="2026-11-17", date_to="2026-11-17", now_fn=now)
    assert other_branch["totals"]["net_sales"] == 0


def test_items_orders_reservations_approvals_days_and_staff_reports(db, busy_day):
    f = dict(branch_id=PECHS, date_from="2026-11-17", date_to="2026-11-17", now_fn=now)
    items = rpt.items(db, **f)
    assert items["rows"][0]["item"] == "Chicken Biryani" and items["rows"][0]["qty"] == 3     # completed 2 + paid 1
    assert items["totals"]["revenue"] == 1260
    orders = rpt.orders(db, **f)
    pickup = orders["rows"][0]
    assert pickup["orders"] == 4 and pickup["completed"] == 1 and pickup["rejected"] == 1
    assert pickup["avg_prep_minutes"] == 20.0 and pickup["avg_accept_minutes"] == 2.0
    assert orders["reasons"] == [{"status": "Rejected", "reason": "Kitchen too busy", "orders": 1}]
    res = rpt.reservations(db, **f)
    assert res["totals"]["bookings"] == 1 and res["totals"]["walk_ins"] == 1 and res["totals"]["covers"] == 3
    assert res["totals"]["no_shows"] == 1 and res["totals"]["no_show_rate_percent"] == 100.0
    ap = rpt.approvals(db, **f)
    assert {r["type"] for r in ap["rows"]} == {"Discount", "Void"}
    assert ap["by_approver"] == [{"approved_by": "Asif Ali", "discounts": 1, "discount_total": 42, "voids": 1,
                                 "void_total": 840}]
    days = rpt.days(db, **f)
    assert days["rows"][0]["expected_cash"] == 5900 and days["rows"][0]["over_short"] == 0
    people = {r["person"]: r for r in rpt.staff(db, **f)["rows"]}
    assert people["Sana Khan"]["payments"] == 1 and people["Sana Khan"]["tips_taken"] == 60
    assert people["Ali Raza"]["amount_taken"] == 1218 and people["Asif Ali"]["voids_approved"] == 1


def test_report_dates_and_csv(db, busy_day):
    assert rpt.period(now_fn=now) == ("2026-11-11", "2026-11-17")
    with pytest.raises(rpt.ReportError, match="after the end"):
        rpt.period("2026-11-18", "2026-11-17")
    with pytest.raises(rpt.ReportError, match="one year"):
        rpt.period("2024-01-01", "2026-01-01")
    text = rpt.to_csv(rpt.sales(db, date_from="2026-11-16", date_to="2026-11-17", now_fn=now)["rows"])
    lines = text.strip().splitlines()
    assert lines[0] == "date,bills_paid,cash,card,online,foodpanda,gift,refunds,net_sales,tips,discounts,points" and len(lines) == 3
    assert rpt.to_csv([]) == ""


# ------------------------------------------------------------------ the API
def login(client, username, pin=PIN):
    r = client.post("/auth/login", json={"username": username, "pin": pin})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_api_is_open_until_the_first_account_then_needs_a_login(client, db):
    assert client.get("/orders").status_code == 200                                    # Phase 1-3 behaviour
    make_user(db, "owner", "Raheel", "admin")
    r = client.get("/orders")
    assert r.status_code == 401 and "Log in first" in r.json()["detail"]
    assert client.get("/orders", headers={"Authorization": "Bearer made-up"}).status_code == 401
    bad = client.post("/auth/login", json={"username": "owner", "pin": "0000"})
    assert bad.status_code == 401
    me = client.get("/auth/me", headers=login(client, "owner")).json()
    assert me["user"]["name"] == "Raheel" and "staff.manage" in me["permissions"]
    assert "pin_hash" not in str(me)


def test_api_permissions_follow_the_role(client, db, team):
    kitchen, cashier, manager = login(client, "imran"), login(client, "sana"), login(client, "asif")
    no = order(db)["order_no"]
    r = client.post(f"/orders/{no}/status", json={"status": "CONFIRMED"}, headers=kitchen)
    assert r.status_code == 403 and "accept or reject" in r.json()["detail"]
    assert client.post(f"/orders/{no}/status", json={"status": "CONFIRMED", "by": "fake name"}, headers=manager).status_code == 200
    assert db.orders.find_one({"_id": no})["status_history"][-1]["by"] == "Asif Ali"     # the login, not the typed name
    assert client.post(f"/orders/{no}/status", json={"status": "READY"}, headers=kitchen).status_code == 200
    assert client.post("/days/start", json={"branch": "PECHS", "opening_float": 1000}, headers=kitchen).status_code == 403
    assert client.post("/days/start", json={"branch": "PECHS", "opening_float": 1000}, headers=cashier).status_code == 201
    bill = client.post("/bills", json={"order_nos": [no]}, headers=cashier).json()
    disc = {"kind": "percent", "value": 10, "reason": "Regular guest"}
    r = client.post(f"/bills/{bill['bill_no']}/discount", json=disc, headers=cashier)
    assert r.status_code == 403 and "username and PIN" in r.json()["detail"]
    r = client.post(f"/bills/{bill['bill_no']}/discount", json={**disc, "approved_by": "Asif"}, headers=cashier)
    assert r.status_code == 403                                                          # a typed name is not enough
    r = client.post(f"/bills/{bill['bill_no']}/discount", headers=cashier,
                    json={**disc, "approver_username": "asif", "approver_pin": PIN})
    assert r.status_code == 200 and r.json()["discount"]["approved_by"] == "Asif Ali"
    assert client.post(f"/bills/{bill['bill_no']}/payments", json={"method": "cash"}, headers=cashier).json()["status"] == "PAID"
    r = client.post(f"/bills/{bill['bill_no']}/void", json={"reason": "Mistake"}, headers=manager)
    assert r.status_code == 200 and r.json()["void"]["approved_by"] == "Asif Ali"       # a manager approves themself
    assert client.get("/reports/sales", headers=cashier).status_code == 403
    assert client.get("/reports/sales", headers=manager).status_code == 200
    assert client.get("/staff/users", headers=manager).status_code == 403
    assert client.get("/activity", params={"ref": bill["bill_no"]}, headers=manager).json()[0]["action"] == "bill.void"


def test_api_branch_limits(client, db):
    make_user(db, "zara", "Zara Gul", "manager", branch_ids=[GULSHAN])
    zara = login(client, "zara")
    no = order(db)["order_no"]                                                           # a PECHS order
    assert client.post(f"/orders/{no}/status", json={"status": "CONFIRMED"}, headers=zara).status_code == 403
    assert client.get("/orders", params={"branch_id": PECHS}, headers=zara).status_code == 403
    assert client.get("/orders", headers=zara).json() == []                              # only Gulshan's (none)
    assert client.post("/days/start", json={"branch": "PECHS", "opening_float": 0}, headers=zara).status_code == 403


def test_api_staff_admin_tokens_and_system_key(client, db, team, monkeypatch):
    admin, cashier = login(client, "owner"), login(client, "sana")
    r = client.post("/staff/users", headers=admin,
                    json={"username": "ali", "name": "Ali Raza", "role": "waiter", "pin": "5791", "branch_ids": [PECHS]})
    assert r.status_code == 201 and r.json()["branch_ids"] == [PECHS] and "pin_hash" not in r.json()
    assert client.post("/staff/users", headers=admin, json={"username": "ali", "name": "X Y", "role": "waiter",
                                                            "pin": "5791"}).status_code == 409
    roles = {r["role"]: r for r in client.get("/staff/roles", headers=admin).json()}
    assert "staff.manage" in roles["admin"]["permissions"] and "staff.manage" not in roles["manager"]["permissions"]
    assert client.put("/staff/roles/admin", json={"permissions": []}, headers=admin).status_code == 409
    # changing someone's role signs them out everywhere
    assert client.patch("/staff/users/sana", json={"role": "waiter"}, headers=admin).status_code == 200
    assert client.get("/auth/me", headers=cashier).status_code == 401
    # own PIN change, logout
    sana = login(client, "sana")
    assert client.post("/auth/pin", json={"old_pin": "0000", "new_pin": "8642"}, headers=sana).status_code == 403
    assert client.post("/auth/pin", json={"old_pin": PIN, "new_pin": "8642"}, headers=sana).status_code == 200
    sana = login(client, "sana", "8642")
    assert client.post("/auth/logout", headers=sana).status_code == 200
    assert client.get("/auth/me", headers=sana).status_code == 401
    # the back-office key is still accepted (as "system")
    monkeypatch.setattr(config, "STAFF_API_KEY", "s3cret")
    assert client.get("/orders", headers={"X-Staff-Key": "s3cret"}).status_code == 200
    assert client.get("/orders", headers={"X-Staff-Key": "wrong"}).status_code == 401


def test_api_tokens_expire(client, db, team):
    old = stf.issue_token(db, stf.get_user(db, "sana"), now_fn=lambda: datetime.now(PKT) - timedelta(hours=9))
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {old['token']}"}).status_code == 401
    fresh = stf.issue_token(db, stf.get_user(db, "sana"))
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {fresh['token']}"}).status_code == 200
    assert not db.staff_sessions.find_one({"_id": fresh["token"]})                       # only a hash of it is stored


def test_reports_api_json_and_csv(client, db, busy_day, team):
    manager = login(client, "asif")
    r = client.get("/reports/sales", params={"branch_id": PECHS, "date_from": "2026-11-17", "date_to": "2026-11-17"},
                   headers=manager)
    assert r.status_code == 200 and r.json()["totals"]["net_sales"] == 1218
    csv_r = client.get("/reports/items", params={"date_from": "2026-11-17", "date_to": "2026-11-17", "format": "csv"},
                       headers=manager)
    assert csv_r.headers["content-type"].startswith("text/csv") and csv_r.text.startswith("item,qty,revenue")
    assert "attachment" in csv_r.headers["content-disposition"]
    assert client.get("/reports/nope", headers=manager).status_code == 404
    assert client.get("/reports/sales", params={"date_from": "2026-11-18", "date_to": "2026-11-17"},
                      headers=manager).status_code == 422
    assert set(client.get("/reports", headers=manager).json()) == set(rpt.REPORTS)


# ------------------------------------------------------------------ the staff app
def test_first_run_creates_the_admin_and_logs_in(monkeypatch, db):
    at = open_staff_app(monkeypatch, db, login=False)
    assert "first-time setup" in at.title[0].value
    at.text_input(key="fa_user").set_value("owner")
    at.text_input(key="fa_name").set_value("Raheel")
    at.text_input(key="fa_pin").set_value("5791")
    at.text_input(key="fa_pin2").set_value("5791").run()
    at.button(key="fa_go").click().run()
    assert not at.exception and "New orders" in title(at) and "PECHS" in header(at)
    assert stf.get_user(db, "owner")["role"] == "admin" and "Staff" in screens(at)


def test_login_form_wrong_then_right_pin_and_logout(monkeypatch, db, team):
    at = open_staff_app(monkeypatch, db, login=False)
    assert at.title[0].value.endswith("Staff login")
    at.button(key="FormSubmitter:login_form-Log in").click().run()
    assert [e.value for e in at.error] == ["Enter your username and PIN."]
    at.text_input(key="login_user").set_value("sana")
    at.text_input(key="login_pin").set_value("0000")
    at.button(key="FormSubmitter:login_form-Log in").click().run()
    assert any("Wrong username or PIN" in e.value for e in at.error)
    at.text_input(key="login_user").set_value("sana")
    at.text_input(key="login_pin").set_value(PIN)
    at.button(key="FormSubmitter:login_form-Log in").click().run()
    assert not at.exception and screens(at) == ["Pickup & delivery", "Bills", "Today",
                                                                                "Live chats", "Complaints", "Riders"]
    assert any("Sana Khan" in e.label for e in at.sidebar.expander)
    at.sidebar.button(key="logout").click().run()
    assert at.title[0].value.endswith("Staff login")
    assert [r["action"] for r in activity.search(db, action="staff.log")][:2] == ["staff.logout", "staff.login"]


def test_idle_staff_are_logged_out(monkeypatch, db, team):
    at = open_staff_app(monkeypatch, db, username="sana", role="cashier")
    at.session_state["last_active"] = 0                                                  # long ago
    at.run()
    assert at.title[0].value.endswith("Staff login") and any("without use" in i.value for i in at.info)


def test_cashier_needs_a_manager_pin_for_a_discount_on_screen(monkeypatch, db, team):
    dys.start_day(db, branch="PECHS", opening_float=0)
    no = bil.create_bill(db, order_nos=[order(db)["order_no"]])["bill_no"]
    at = open_staff_app(monkeypatch, db, username="sana", role="cashier")
    go(at, "Bills")
    at.number_input(key=f"{no}_disc_value").set_value(10).run()
    at.button(key=f"{no}_disc_go").click().run()
    assert any("username and PIN" in e.value for e in at.error) and db.bills.find_one({"_id": no})["discount"] is None
    at.text_input(key=f"{no}_disc_mgr").set_value("asif")
    at.text_input(key=f"{no}_disc_pin").set_value(PIN).run()
    at.button(key=f"{no}_disc_go").click().run()
    bill = db.bills.find_one({"_id": no})
    assert bill["discount"]["approved_by"] == "Asif Ali" and bill["discount"]["by"] == "Sana Khan"
    assert at.session_state[f"{no}_disc_pin"] in (None, "")                              # the PIN is not kept


def test_kitchen_sees_only_kitchen_screens(monkeypatch, db, team):
    order(db)
    at = open_staff_app(monkeypatch, db, username="imran", role="kitchen")
    assert screens(at) == ["Kitchen", "Kitchen display", "Today", "Stock", "Purchasing", "Stock count"]
    assert title(at).endswith(" Kitchen") and "PECHS" in header(at) and not at.button(key="logout").disabled
    assert not [b for b in at.button if b.key and b.key.endswith("_CONFIRMED")]          # no Accept buttons for the kitchen


def test_admin_adds_a_person_resets_a_pin_and_changes_a_role(monkeypatch, db, team):
    at = open_staff_app(monkeypatch, db, username="owner", role="admin")
    go(at, "Staff")
    assert not at.exception and at.dataframe
    at.text_input(key="su_new_user").set_value("ali")
    at.text_input(key="su_new_name").set_value("Ali Raza")
    at.selectbox(key="su_new_role").set_value("host")
    at.text_input(key="su_new_pin").set_value("5791").run()
    at.button(key="su_add").click().run()
    assert stf.get_user(db, "ali")["role"] == "host" and stf.login(db, "ali", "5791")
    at.selectbox(key="su_pick").set_value("sana").run()
    at.text_input(key="su_pin_sana").set_value("8642").run()
    at.button(key="su_setpin_sana").click().run()
    assert stf.login(db, "sana", "8642")
    at.selectbox(key="role_pick").set_value("waiter").run()
    at.multiselect(key="role_perms_waiter").set_value(["orders.view", "bills.manage"]).run()
    at.button(key="role_save_waiter").click().run()
    assert stf.role_permissions(db, "waiter") == ["orders.view", "bills.manage"]
    assert not at.exception


def test_reports_and_activity_screens(monkeypatch, db, busy_day, team):
    at = open_staff_app(monkeypatch, db, username="asif", role="manager")
    go(at, "Reports")
    at.date_input(key="rep_from").set_value(T0.date()).run()
    at.date_input(key="rep_to").set_value(T0.date()).run()
    for name in rpt.REPORTS:
        at.radio(key="rep_name").set_value(name).run()
        assert not at.exception, name
    at.radio(key="rep_name").set_value("sales").run()
    assert {m.label: m.value for m in at.metric}["Net sales"] == "1,218"
    go(at, "Activity")
    at.date_input(key="act_day").set_value(T0.date()).run()
    at.selectbox(key="act_group").set_value("Bills and payments").run()
    assert not at.exception and any("entries" in c.value for c in at.caption)
    at.text_input(key="act_text").set_value(busy_day["void_bill"]).run()
    assert not at.exception
