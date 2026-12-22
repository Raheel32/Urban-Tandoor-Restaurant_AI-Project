"""Ratings after an order (app/ratings.py, docs/RATINGS.md): the rules, the automatic complaint, the numbers, the stars
customers see, the app's API, the WhatsApp questions and the staff screen."""
from datetime import timedelta

import pytest

from app import complaints as cmp
from app import config, menu_settings, ratings
from app import orders as svc
from app import whatsapp as wa
from chatbot.clock import now_pkt
from tests.staffkit import go, open_staff_app, screens
from tests.test_chat_api import PICKUP, api, chat_with_biryani, llm, new_chat, register  # noqa: F401  (fixtures)
from tests.test_chatbot_agent import say
from tests.test_whatsapp import NUMBER, fake, post, payload, sent, tap, text  # noqa: F401  (fixtures)

PECHS, GULSHAN = "UTG-KHI-001", "UTG-KHI-002"


def ago(minutes=0):
    return lambda: now_pkt() - timedelta(minutes=minutes)


def finished(db, minutes=40, items=("MENU001",), branch="PECHS", **extra):
    o = svc.create_order(db, branch=branch, order_type="pickup", customer_name="Ali Khan", phone="0300 1234567",
                         items=[{"menu_id": m, "quantity": 1} for m in items], now_fn=ago(minutes + 30))
    for status in (svc.CONFIRMED, svc.READY, svc.COMPLETED):
        svc.change_status(db, o["order_no"], status, phone_confirmed=True, now_fn=ago(minutes))
    if extra:
        db.orders.update_one({"_id": o["order_no"]}, {"$set": extra})
    return svc.get_order(db, o["order_no"])


# ------------------------------------------------------------------ the rules
def test_a_good_rating_opens_no_complaint(db):
    o = finished(db)
    r = ratings.save(db, order=o, food=5, service=4, dishes={"MENU001": 5}, comment="Zabardast biryani")
    assert (r["food"], r["service"], r["low"], r["complaint_no"]) == (5, 4, False, None)
    assert r["dishes"][0]["name"] == "Chicken Biryani" and db.complaints.count_documents({}) == 0
    assert db.activity_log.count_documents({"action": "rating.received"}) == 1


@pytest.mark.parametrize("stars, low", [(1, True), (2, True), (3, False)])
def test_one_or_two_stars_open_a_complaint(db, stars, low):
    ratings.save(db, order=finished(db), food=stars, service=5)
    assert db.complaints.count_documents({}) == int(low)


def test_adding_more_updates_the_same_complaint(db):
    o = finished(db)
    ratings.save(db, order=o, food=2)
    ratings.save(db, order=o, service=1)
    r = ratings.save(db, order=o, comment="Thanda tha aur late aaya")
    c = cmp.get(db, r["complaint_no"])
    assert db.complaints.count_documents({}) == 1 and c["kind"] == "quality"
    assert c["text"] == 'Food 2/5 · Service 1/5 - "Thanda tha aur late aaya"'
    cmp.resolve(db, c["_id"], message="Maazrat, dobara nahi hoga.", by="Sana")
    ratings.save(db, order=o, food=1)                                             # an answered complaint stays closed
    assert db.complaints.count_documents({}) == 1 and cmp.get(db, c["_id"])["text"].startswith("Food 2/5")


def test_a_low_dish_or_low_service_also_counts(db):
    r = ratings.save(db, order=finished(db), food=4, service=4, dishes={"MENU001": 1})
    assert "Chicken Biryani 1/5" in cmp.get(db, r["complaint_no"])["text"]
    r = ratings.save(db, order=finished(db), food=5, service=2)
    assert cmp.get(db, r["complaint_no"])["kind"] == "other"


def test_a_problem_reported_before_gets_a_note_instead_of_a_second_complaint(db):
    o = finished(db)
    c = cmp.create(db, order=o, kind="late", text="Bohat late tha")
    r = ratings.save(db, order=o, food=1, service=1)
    c = cmp.get(db, c["_id"])
    assert r["complaint_no"] == c["_id"] and db.complaints.count_documents({}) == 1
    assert c["text"] == "Bohat late tha" and c["notes"][0]["text"].startswith("Food 1/5") and c["status"] == "open"


def test_what_is_refused(db):
    o = finished(db)
    for bad in (0, 6, True, "5"):
        with pytest.raises(ratings.RatingError, match="1 to 5"):
            ratings.save(db, order=o, food=bad)
    with pytest.raises(ratings.RatingError, match="food first"):
        ratings.save(db, order=o, service=5)
    with pytest.raises(ratings.RatingError, match="not in this order"):
        ratings.save(db, order=o, food=5, dishes={"MENU999": 5})
    fresh = svc.create_order(db, branch="PECHS", order_type="pickup", customer_name="Ali Khan", phone="0300 1234567",
                             items=[{"menu_id": "MENU001", "quantity": 1}])
    for order in (fresh, finished(db, minutes=8 * 24 * 60)):
        with pytest.raises(ratings.RatingError, match="completed order"):
            ratings.save(db, order=order, food=5)
    assert db.ratings.count_documents({}) == 0


def test_a_deal_counts_as_its_dishes():
    order = {"lines": [{"menu_id": "MENU001", "item_name": "Chicken Biryani"},
                       {"menu_id": "DEAL01", "deal_id": "DEAL01", "item_name": "Lunch Deal", "parts": [
                           {"menu_id": "MENU001", "item_name": "Chicken Biryani"}, {"menu_id": "MENU050", "item_name": "Raita"}]}]}
    assert [d["menu_id"] for d in ratings.rateable(order)] == ["MENU001", "MENU050"]


# ------------------------------------------------------------------ the numbers, and what customers see
def test_averages_per_branch_and_dish(db):
    ratings.save(db, order=finished(db), food=5, service=5, dishes={"MENU001": 5})
    ratings.save(db, order=finished(db), food=2, service=4, dishes={"MENU001": 2})
    ratings.save(db, order=finished(db, branch="Gulshan-e-Iqbal"), food=4, service=3)
    s = ratings.stats(db, branch_ids=[PECHS, GULSHAN])
    assert s["total"] == {"ratings": 3, "food": 3.7, "service": 4.0, "low": 1}
    assert [(b["ratings"], b["food"]) for b in s["branches"]] == [(2, 3.5), (1, 4.0)]
    assert s["dishes"] == [{"menu_id": "MENU001", "name": "Chicken Biryani", "ratings": 2, "average": 3.5, "low": 1}]


def test_customers_see_stars_from_five_ratings_unless_staff_hide_them(api, db):
    def biryani():
        return next(i for s in api.get("/chat/menu").json()["sections"] for i in s["items"] if i["menu_id"] == "MENU001")
    for n in range(4):
        ratings.save(db, order=finished(db), food=5, service=5, dishes={"MENU001": 5}, comment="secret words")
    assert biryani()["rating"] is None
    ratings.save(db, order=finished(db), food=5, service=5, dishes={"MENU001": 3})
    assert biryani()["rating"] == {"average": 4.6, "count": 5}
    assert "secret words" not in api.get("/chat/menu").text
    menu_settings.set_show_ratings(db, False, by="Asif")
    assert biryani()["rating"] is None and menu_settings.show_coming_soon(db) is True


# ------------------------------------------------------------------ the app
def placed_in_app(api, db, headers=None):
    sid, _ = chat_with_biryani(api, headers)
    token = api.post(f"/chat/{sid}/checkout/review", json=PICKUP, headers=headers or {}).json()["token"]
    assert api.post(f"/chat/{sid}/checkout/place", json={"token": token}, headers=headers or {}).status_code == 200
    return sid, db.orders.find_one({}, sort=[("_id", -1)])["_id"]


def test_the_app_asks_after_thirty_minutes_and_saves(api, db):
    sid, no = placed_in_app(api, db)
    assert api.post(f"/chat/{sid}/orders/{no}/rating", json={"food": 5, "service": 5}).status_code == 409   # not finished
    for status in (svc.CONFIRMED, svc.READY, svc.COMPLETED):
        svc.change_status(db, no, status, phone_confirmed=True)
    assert api.get(f"/chat/{sid}/rating-question").json() == {"order": None}                     # finished just now
    assert api.get(f"/chat/{sid}/orders/{no}").json()["rating"]["can_rate"] is True              # but they may already rate
    db.orders.update_one({"_id": no}, {"$set": {"completed_at": ago(31)().isoformat(timespec="seconds")}})
    asked = api.get(f"/chat/{sid}/rating-question").json()["order"]
    assert asked["order_no"] == no and asked["rating"]["rateable"] == [{"menu_id": "MENU001", "name": "Chicken Biryani"}]
    out = api.post(f"/chat/{sid}/orders/{no}/rating", json={"food": 2, "service": 5, "comment": "Namak zyada tha",
                                                            "dishes": [{"menu_id": "MENU001", "stars": 2}]}).json()
    assert out["rating"]["rated"] and out["rating"]["low"] and "Namak zyada tha" in out["complaint"]["text"]
    assert api.get(f"/chat/{sid}/rating-question").json() == {"order": None}
    stranger = new_chat(api)["sid"]
    assert api.post(f"/chat/{stranger}/orders/{no}/rating", json={"food": 1, "service": 1}).status_code == 404
    assert api.post(f"/chat/{sid}/orders/{no}/rating", json={"food": 9, "service": 1}).status_code == 422


# ------------------------------------------------------------------ WhatsApp
def on_whatsapp(db, minutes=40, last_in=20, **kw):
    o = finished(db, minutes=minutes, whatsapp_to=NUMBER, **kw)
    db.whatsapp_chats.update_one({"_id": NUMBER}, {"$set": {"last_in": ago(last_in)().isoformat(timespec="seconds")}},
                                 upsert=True)
    return o["order_no"]


def ids(p):
    act = p["interactive"]["action"]
    return [r["id"] for s in act["sections"] for r in s["rows"]] if "sections" in act else \
        [b["reply"]["id"] for b in act["buttons"]]


def test_whatsapp_asks_once_and_only_when_it_should(db, fake):
    no = on_whatsapp(db)
    assert wa.ask_ratings(db) == 1 and wa.ask_ratings(db) == 0
    assert ids(fake.sent[0]) == [f"rate|{no}|food|{n}" for n in (5, 4, 3, 2, 1)]
    assert all(len(r["title"]) <= 24 and "…" not in r["title"]
               for r in fake.sent[0]["interactive"]["action"]["sections"][0]["rows"])
    on_whatsapp(db, minutes=10)                                   # finished 10 minutes ago: too early
    on_whatsapp(db, minutes=7 * 60)                               # too long ago
    ratings.save(db, order=svc.get_order(db, on_whatsapp(db)), food=5, service=5)      # rated in the app already
    assert wa.ask_ratings(db) == 0
    on_whatsapp(db, last_in=1)                                    # the customer is writing: wait, do not give up
    assert wa.ask_ratings(db) == 0
    on_whatsapp(db, last_in=20)
    assert wa.ask_ratings(db) == 2 and len(fake.sent) == 3


def test_whatsapp_closed_window_or_meta_problem_is_quiet(db, fake):
    on_whatsapp(db, last_in=25 * 60)
    assert wa.ask_ratings(db) == 0
    on_whatsapp(db)
    fake.fail = True
    assert wa.ask_ratings(db) == 0 and fake.sent == []


def test_whatsapp_happy_customer_rates_food_service_and_dishes(api, db, fake):
    no = on_whatsapp(db)
    wa.ask_ratings(db)
    post(api, payload(tap(f"rate|{no}|food|5", kind="list_reply")))
    assert ids(sent(fake)[-1])[0] == f"rate|{no}|service|5"
    post(api, payload(text("4 stars")))                           # typed instead of tapped
    assert ids(sent(fake)[-1]) == [f"ratedish|{no}", f"ratedone|{no}"]
    post(api, payload(tap(f"ratedish|{no}")))
    assert ids(sent(fake)[-1])[0] == f"rate|{no}|MENU001|5"
    post(api, payload(tap(f"rate|{no}|MENU001|5", kind="list_reply")))
    assert "Shukriya" in sent(fake)[-1]["text"]["body"]
    r = ratings.get(db, no)
    assert (r["food"], r["service"], r["dishes"][0]["stars"], r["source"]) == (5, 4, 5, "whatsapp")


def test_whatsapp_unhappy_customer_is_asked_what_went_wrong(api, db, fake):
    no = on_whatsapp(db)
    wa.ask_ratings(db)
    post(api, payload(tap(f"rate|{no}|food|1", kind="list_reply")))
    assert db.complaints.count_documents({}) == 1                 # already saved, even if they stop here
    post(api, payload(tap(f"rate|{no}|service|3", kind="list_reply")))
    assert ids(sent(fake)[-1]) == [f"ratedone|{no}"]
    post(api, payload(text("Naan jala hua tha")))                 # goes to the complaint, not to the AI
    assert "Naan jala hua tha" in db.complaints.find_one()["text"] and "team" in sent(fake)[-1]["text"]["body"]


def test_whatsapp_other_words_go_to_the_normal_chat(api, db, fake, llm):
    on_whatsapp(db)
    wa.ask_ratings(db)
    llm.script.append(say("Ji zaroor!"))
    post(api, payload(text("ek biryani aur bhej dein")))
    assert "Ji zaroor!" in str(sent(fake)[-1])
    assert db.ratings.count_documents({}) == 0 and "rating_wait" not in db.whatsapp_chats.find_one({"_id": NUMBER})


def test_whatsapp_cannot_rate_someone_elses_order(api, db, fake):
    no = finished(db)["order_no"]
    db.orders.update_one({"_id": no}, {"$set": {"whatsapp_to": "923119999999"}})
    post(api, payload(tap(f"rate|{no}|food|1", kind="list_reply")))
    assert db.ratings.count_documents({}) == 0 and "nahi hua tha" in sent(fake)[-1]["text"]["body"]


# ------------------------------------------------------------------ staff
def test_the_staff_screen(monkeypatch, db):
    at = go(open_staff_app(monkeypatch, db), "Ratings")
    assert not at.exception and any("No ratings yet" in i.value for i in at.info)
    ratings.save(db, order=finished(db), food=1, service=4, dishes={"MENU001": 2}, comment="Thanda tha")
    at = at.run()
    assert not at.exception and {m.label: m.value for m in at.metric}["Food"] == "1.0 ⭐"
    tables = " ".join(str(d.value.to_dict()) for d in at.dataframe)
    assert "Thanda tha" in tables and "Chicken Biryani" in tables and "CMP-" in tables
    at.toggle(key="rtg_public").set_value(False).run()
    assert not at.exception and menu_settings.show_ratings(db) is False


def test_only_managers_see_ratings(monkeypatch, db):
    assert "Ratings" in screens(open_staff_app(monkeypatch, db, username="mgr", name="Sana", role="manager"))
    assert "Ratings" not in screens(open_staff_app(monkeypatch, db, username="cook", name="Ali", role="kitchen"))


def test_switched_off(monkeypatch, db, fake):
    monkeypatch.setattr(config, "RATINGS_ENABLED", False)
    no = on_whatsapp(db)
    assert wa.ask_ratings(db) == 0 and ratings.waiting(db, [no]) is None
