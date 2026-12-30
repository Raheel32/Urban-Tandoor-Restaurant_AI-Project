"""The counter stand, the stamp card, the suggestion box, refer a friend and the wheel (docs/HUB.md, docs/STAMP_CARD.md)."""
from collections import Counter
from datetime import timedelta

import pytest

from app import bills, config, customers, hub, loyalty, orders, rewards, suggestions
from app.dashboard.actions import ACTIONS
from chatbot import suggest
from chatbot.clock import now_pkt
from tests.test_chat_api import api, chat_with_biryani, llm, register          # noqa: F401
from tests.test_dash import PECHS, admin                                        # noqa: F401
from tests.test_loyalty import PHONE, balance, finish, give, order

GULSHAN, FRIEND = "UTG-KHI-002", "+923331234567"


def account(db, phone=PHONE, name="Ali Khan"):
    customers.register(db, phone=phone, name=name, pin="4826")
    return phone


def done(db, phone=PHONE, **kw):
    """One completed order of this member (PKR 840 of food)."""
    return finish(db, orders.create_order(db, branch="PECHS", order_type="pickup", customer_name="Guest", phone=phone,
                                          items=[{"menu_id": "MENU001", "quantity": kw.pop("qty", 2)}], account=phone, **kw)["order_no"])["_id"]


# ------------------------------------------------------------------ popular
def test_popular_shows_food_before_drinks_and_water(db):
    items = lambda *rows: [{"menu_id": m, "name": m, "can_add": True, "status": "AVAILABLE", "special": s} for m, s in rows]   # noqa: E731
    sections = [{"category": "Beverages", "items": items(("WATER", False))}, {"category": "Desserts", "items": items(("KHEER", False))},
                {"category": "BBQ", "items": items(("BOTI", False), ("KABAB", True), ("TIKKA", False))}]
    now = now_pkt()
    db.orders.insert_one({"_id": "X", "business_date": now.date().isoformat(), "status": "COMPLETED", "branch_id": PECHS,
                          "lines": [{"menu_id": "WATER", "qty": 90}, {"menu_id": "TIKKA", "qty": 2}]})
    assert suggest.popular(db, sections, PECHS, limit=5) == ["KABAB", "TIKKA", "BOTI", "KHEER", "WATER"]     # a kabab leads (chatbot/suggest.py)


# ------------------------------------------------------------------ the stand and its page
def test_wifi_is_only_on_the_page_of_the_stand(api, db, admin):
    stand = admin.get("stand").json()
    code = stand["url"].rsplit("/", 1)[1]
    assert stand["url"] == f"{config.CUSTOMER_APP_URL}/#/hub/{code}" and not stand["wifi_on"]
    r = admin.do("stand.save", wifi_on=True, wifi_name="UT Guest", wifi_password="chai  12345", instagram="@urban.tandoor",
                 google_review="https://g.page/r/abc/review")
    assert r.status_code == 200 and "print the stand again" in r.json()["message"], r.text
    page = api.get("/club/hub", params={"code": code}).json()
    assert page == {"branch": {"id": PECHS, "name": "PECHS"}, "wifi": {"name": "UT Guest", "password": "chai  12345"},
                    "instagram": "https://www.instagram.com/urban.tandoor/", "google_review": "https://g.page/r/abc/review"}
    for wrong in (None, "abcdefgh1234", "x", "$ne"):
        page = api.get("/club/hub", params={"code": wrong} if wrong else {}).json()
        assert page["wifi"] is None and page["branch"] is None and page["google_review"] is None
    assert "chai" not in str(list(db.activity_log.find()))                 # the password is not in the log
    assert admin.get("stand").json()["url"] == stand["url"]                # the printed stand keeps working


@pytest.mark.parametrize("change, words", [
    ({"wifi_on": True}, "Wi-Fi name"), ({"wifi_name": "x", "wifi_password": "short"}, "8 to 63"),
    ({"instagram": "https://evil.example/urban"}, "Instagram"), ({"google_review": "http://g.page/r/1"}, "Google review"),
    ({"google_review": "https://google.com.evil.example/r"}, "Google review"), ({"google_review": "javascript:alert(1)"}, "Google review")])
def test_wrong_stand_settings_are_refused(db, admin, change, words):
    r = admin.do("stand.save", **change)
    assert r.status_code == 422 and words in r.json()["detail"]


# ------------------------------------------------------------------ suggestions
def test_a_suggestion_reaches_the_right_branch_without_a_name(api, db, admin):
    code = hub.get(db, PECHS)["code"]
    assert api.post("/club/suggestions", json={"text": "  Raita   thori thandi ho ", "code": code}).status_code == 201
    saved = db.suggestions.find_one()
    assert saved["text"] == "Raita thori thandi ho" and saved["branch_id"] == PECHS and saved["phone"] is None
    assert set(saved) == {"_id", "text", "phone", "branch_id", "status", "created_at"}          # nothing that says who wrote it
    suggestions.add(db, text="From home", phone="0300 1234567")
    suggestions.add(db, text="For the other branch", branch_id=GULSHAN)
    seen = admin.get("suggestions").json()
    assert {r["text"] for r in seen["rows"]} == {"Raita thori thandi ho", "From home"} and seen["waiting"] == 2
    assert admin.do("suggestion.done", id=saved["_id"]).status_code == 200
    assert admin.do("suggestion.done", id=saved["_id"]).status_code == 404
    assert suggestions.waiting(db, PECHS) == 1 and suggestions.waiting(db, GULSHAN) == 2
    other = db.suggestions.find_one({"branch_id": GULSHAN})["_id"]
    assert admin.do("suggestion.done", id=other).status_code == 404                             # not this branch's


def test_suggestions_are_checked_and_limited(api, db, monkeypatch):
    for body in ({"text": "abc"}, {"text": "    "}, {"text": "x" * 601}, {"text": "Very nice food", "phone": "12"}):
        assert api.post("/club/suggestions", json=body).status_code == 422, body
    monkeypatch.setattr(config, "SUGGESTIONS_PER_IP_DAY", 2)
    monkeypatch.setattr("app.routers.club.client_ip", lambda request: "39.40.1.2")
    codes = [api.post("/club/suggestions", json={"text": "Bohat acha khana"}).status_code for _ in range(3)]
    assert codes == [201, 201, 429]


# ------------------------------------------------------------------ the stamp card
def test_the_card_draws_the_same_counter_as_the_bonus(api, db):
    head = register(api)
    assert api.get("/club/card").status_code == 401
    card = api.get("/club/card", headers=head).json()
    assert card["loyalty"]["stamps"] == 0 and card["member"]["code"].startswith("UT-") and card["spin"] is None
    db.loyalty.insert_one({"_id": PHONE, "points": 0, "earned": 0, "used": 0, "orders": 9})
    done(db, qty=1)                                                        # PKR 420 is below the smallest order that counts
    assert api.get("/club/card", headers=head).json()["loyalty"]["stamps"] == 9
    done(db)
    after = api.get("/club/card", headers=head).json()["loyalty"]
    assert after["stamps"] == 0 and after["cards_full"] == 1 and balance(db) == 42 + 84 + 200


def test_scanning_the_card_gives_the_bill_to_the_member(api, db, admin):
    head = register(api)
    no = finish(db, order(db, account=None)["order_no"])["_id"]
    bill = bills.create_bill(db, order_nos=[no])["bill_no"]
    code = api.get("/club/card", headers=head).json()["member"]["code"]
    r = admin.do("bill.points", bill_no=bill, what="add", code=code.lower().replace("-", " "))
    assert r.status_code == 200 and "Stamp card: 1 of 10" in r.json()["message"], r.text
    assert balance(db) == 84
    assert admin.do("bill.points", bill_no=bill, what="add", code=code).status_code == 409         # one bill, one stamp
    assert db.loyalty.find_one({"_id": PHONE})["orders"] == 1


def test_a_photo_of_the_code_is_worth_nothing_later(db):
    account(db)
    now = now_pkt()
    code = rewards.member_code(db, PHONE, lambda: now)["code"]
    assert rewards.member_code(db, PHONE, lambda: now + timedelta(seconds=30))["code"] == code     # not a new one every time
    assert rewards.phone_of_code(db, code, lambda: now + timedelta(seconds=299)) == PHONE
    assert rewards.member_code(db, PHONE, lambda: now + timedelta(seconds=250))["code"] != code
    for wrong, when in ((code, now + timedelta(seconds=301)), ("UT-AAAAAAAA", now), ("", now), (None, now), ({"$ne": 1}, now)):
        with pytest.raises(rewards.RewardError):
            rewards.phone_of_code(db, wrong, lambda: when)


# ------------------------------------------------------------------ refer a friend
def join(api, db, code, phone="0333 1234567"):
    r = api.post("/customer/register", json={"phone": phone, "name": "Sara", "pin": "4826", "ref": code})
    assert r.status_code == 200, r.text


def test_both_get_a_stamp_after_the_friends_first_order(api, db):
    account(db)
    code = rewards.referral_code(db, PHONE)
    assert code == rewards.referral_code(db, PHONE) and len(code) == 6
    join(api, db, code)
    assert loyalty.customer_view(db, PHONE)["stamps"] == 0                 # nothing for signing up
    done(db, FRIEND, qty=1)                                                # too small to count
    assert loyalty.customer_view(db, PHONE)["stamps"] == 0
    done(db, FRIEND)
    assert loyalty.customer_view(db, PHONE)["stamps"] == 1 and loyalty.customer_view(db, FRIEND)["stamps"] == 2
    done(db, FRIEND)                                                       # only once
    assert loyalty.customer_view(db, PHONE)["stamps"] == 1 and loyalty.customer_view(db, FRIEND)["stamps"] == 3
    card = rewards.card(db, PHONE)["referral"]
    assert (card["done"], card["waiting"]) == (1, 0) and card["link"].endswith(f"/#/r/{code}")
    assert "333" not in str(rewards.card(db, PHONE))                       # who the friend is stays private


def test_an_extra_stamp_can_fill_the_card(api, db):
    account(db)
    give(db, 0, count=9)
    join(api, db, rewards.referral_code(db, PHONE))
    done(db, FRIEND)
    view = loyalty.customer_view(db, PHONE)
    assert view["cards_full"] == 1 and view["stamps"] == 0 and balance(db) == 200


def test_referrals_that_do_not_count(api, db, monkeypatch):
    account(db)
    code = rewards.referral_code(db, PHONE)
    assert not rewards.joined_with(db, PHONE, code)                        # yourself
    finish(db, orders.create_order(db, branch="PECHS", order_type="pickup", customer_name="Sara", phone=FRIEND,
                                   items=[{"menu_id": "MENU001", "quantity": 1}])["order_no"])
    join(api, db, code)                                                    # has eaten here before
    for i, wrong in enumerate(("ZZZZZZ", "", "x" * 20)):
        join(api, db, wrong, phone=f"0344 123456{i}")                      # a wrong code never stops a sign-up
    assert db.referrals.count_documents({}) == 0
    rewards.switch(db, "referral", False, by="boss")
    assert not rewards.joined_with(db, "+923451234567", code) and rewards.card(db, PHONE)["referral"] is None


def counter_order(db, phone, how_many=1):
    """A walk-in order whose bill gets the member's scanned card. Returns the bill's number."""
    no = finish(db, orders.create_order(db, branch="PECHS", order_type="pickup", customer_name="Walk in", phone="0300 9999999",
                                        items=[{"menu_id": "MENU001", "quantity": 2}])["order_no"])["_id"]
    bill = bills.create_bill(db, order_nos=[no])["bill_no"]
    loyalty.link_bill(db, bill, rewards.phone_of_code(db, rewards.member_code(db, phone)["code"]), by="cashier")
    return bill


def void(db, bill):
    bills.void_bill(db, bill, reason="Wrong table", approved_by="Omar Khan", by="cashier")


def test_deleting_the_account_and_joining_again_gives_nothing(db):
    account(db)
    code = rewards.referral_code(db, PHONE)
    for joined in (True, False, False):
        account(db, FRIEND, "Sara")
        assert rewards.joined_with(db, FRIEND, code) is joined
        counter_order(db, FRIEND)
        assert loyalty.customer_view(db, PHONE)["stamps"] == 1
        customers.forget(db, FRIEND, "4826")
    assert "3331234567" not in str(list(db.past_members.find()))
    account(db, "+923331110000", "New")                                    # somebody who never ordered may still come through a friend
    customers.forget(db, "+923331110000", "4826")
    account(db, "+923331110000", "New")
    assert rewards.joined_with(db, "+923331110000", code)


def test_a_voided_bill_takes_the_stamps_back(db):
    account(db)
    account(db, FRIEND, "Sara")
    rewards.switch(db, "spin", True, by="boss")
    rewards.joined_with(db, FRIEND, rewards.referral_code(db, PHONE))
    bill = counter_order(db, FRIEND)
    have = lambda: (loyalty.customer_view(db, FRIEND)["stamps"], loyalty.customer_view(db, PHONE)["stamps"])            # noqa: E731
    assert have() == (2, 1) and rewards.spin_order(db, FRIEND)
    no = db.bills.find_one({"_id": bill})["order_nos"][0]
    void(db, bill)
    assert have() == (0, 0) and balance(db, FRIEND) == 0 and rewards.spin_order(db, FRIEND) is None
    bills.create_bill(db, order_nos=[no])                                  # the right bill now: everything is back, once
    loyalty.settle(db, no)
    assert have() == (2, 1) and balance(db, FRIEND) == 84 and rewards.spin_order(db, FRIEND) == no


def test_a_full_card_is_paid_once_also_with_a_voided_bill(db):
    account(db)
    db.loyalty.insert_one({"_id": PHONE, "points": 0, "earned": 0, "used": 0, "orders": 9})
    bill = counter_order(db, PHONE)
    assert balance(db) == 284 and loyalty.customer_view(db, PHONE)["cards_full"] == 1
    no = db.bills.find_one({"_id": bill})["order_nos"][0]
    void(db, bill)
    assert balance(db) == 0 and loyalty.customer_view(db, PHONE)["stamps"] == 9
    bills.create_bill(db, order_nos=[no])
    loyalty.settle(db, no)
    assert balance(db) == 284 and loyalty.customer_view(db, PHONE)["cards_full"] == 1


def test_orders_from_before_the_stamp_card_keep_their_stamp(db):
    account(db)
    bill = counter_order(db, PHONE)
    no = db.bills.find_one({"_id": bill})["order_nos"][0]
    db.orders.update_one({"_id": no}, {"$unset": {"stamp": ""}})           # as saved by the version before
    loyalty.settle(db, no)
    assert loyalty.customer_view(db, PHONE)["stamps"] == 1
    void(db, bill)
    assert loyalty.customer_view(db, PHONE)["stamps"] == 0


def test_a_member_is_rewarded_for_a_limited_number_of_friends(api, db, monkeypatch):
    monkeypatch.setattr(config, "REFERRAL_MAX_PER_MONTH", 1)
    account(db)
    for n in (1, 2):
        join(api, db, rewards.referral_code(db, PHONE), phone=f"0333 000000{n}")
        done(db, f"+92333000000{n}")
    assert loyalty.customer_view(db, PHONE)["stamps"] == 1
    assert loyalty.customer_view(db, "+923330000002")["stamps"] == 2       # the friend is not punished


def test_a_pin_made_at_checkout_counts_for_the_friend_too(api, db):
    account(db)
    sid, _ = chat_with_biryani(api)
    review = api.post(f"/chat/{sid}/checkout/review", json={"order_type": "pickup", "name": "Sara", "phone": "0333 1234567"}).json()
    r = api.post(f"/chat/{sid}/checkout/place", json={"token": review["token"], "new_pin": "4826", "ref": rewards.referral_code(db, PHONE)})
    assert r.status_code == 200, r.text
    finish(db, r.json()["order"]["order_no"])
    assert loyalty.customer_view(db, PHONE)["stamps"] == 1


# ------------------------------------------------------------------ the wheel
def test_the_wheel_is_off_until_staff_switch_it_on(api, db, admin):
    head = register(api)
    done(db)
    assert api.get("/club/card", headers=head).json()["spin"] is None and api.post("/club/spin", headers=head).status_code == 409
    assert admin.do("loyalty.extra", what="spin", on=True).status_code == 200
    assert api.get("/club/card", headers=head).json()["spin"]["ready"] is True
    assert admin.do("loyalty.extra", what="everything", on=True).status_code == 422


def test_one_spin_per_order_and_the_points_are_paid_once(api, db):
    head = register(api)
    rewards.switch(db, "spin", True, by="boss")
    assert api.post("/club/spin", headers=head).status_code == 409         # no order yet
    done(db, qty=1)
    assert api.post("/club/spin", headers=head).status_code == 409         # too small
    done(db)
    won = api.post("/club/spin", headers=head).json()["points"]
    assert won in rewards.prizes() and balance(db) == 42 + 84 + won
    assert api.post("/club/spin", headers=head).status_code == 409
    assert loyalty.balance(db, PHONE) == 126 + won


def test_a_spin_that_was_not_paid_is_kept(db, monkeypatch):
    account(db)
    rewards.switch(db, "spin", True, by="boss")
    done(db)
    monkeypatch.setattr(loyalty, "add_points", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("database away")))
    with pytest.raises(RuntimeError):
        rewards.spin(db, PHONE)
    monkeypatch.undo()
    assert rewards.spin(db, PHONE)["points"] in rewards.prizes()


def test_old_orders_and_other_peoples_orders_have_no_spin(db):
    account(db)
    account(db, FRIEND, "Sara")
    rewards.switch(db, "spin", True, by="boss")
    no = done(db)
    assert rewards.spin_order(db, PHONE) == no and rewards.spin_order(db, FRIEND) is None
    assert rewards.spin_order(db, PHONE, lambda: now_pkt() + timedelta(days=config.SPIN_DAYS, minutes=1)) is None


def test_prizes_come_out_as_often_as_the_settings_say():
    assert config._prizes("10:40, 20:x, 0:5, 30:15") == [(10, 40), (30, 15)] and config._prizes("") == []
    seen = Counter(rewards._random.choices(rewards.prizes(), weights=[w for _, w in config.SPIN_PRIZES], k=20000))
    assert sum(p * n for p, n in seen.items()) / 20000 == pytest.approx(24.5, abs=1)


# ------------------------------------------------------------------ switches, deleting an account
def test_loyalty_off_switches_everything_off(db):
    account(db)
    rewards.switch(db, "spin", True, by="boss")
    loyalty.set_on(db, False, by="boss")
    card = rewards.card(db, PHONE)
    assert card["member"] is None and card["referral"] is None and card["spin"] is None


def test_a_deleted_account_leaves_no_number_behind(api, db):
    account(db)
    rewards.switch(db, "spin", True, by="boss")
    join(api, db, rewards.referral_code(db, PHONE))
    done(db)
    rewards.spin(db, PHONE)
    rewards.member_code(db, PHONE)
    suggestions.add(db, text="Please call me", phone=PHONE)
    customers.forget(db, PHONE, "4826")
    for name in ("member_codes", "referrals", "spins", "suggestions", "loyalty", "loyalty_log"):
        assert PHONE not in str(list(db[name].find())), name


def test_every_new_button_has_a_permission():
    assert all(ACTIONS[n][1] for n in ("stand.save", "suggestion.done", "loyalty.extra"))
