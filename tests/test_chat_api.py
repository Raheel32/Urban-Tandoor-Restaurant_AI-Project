"""The customer app's API (/chat, /customer, /customers): chat sessions, cart buttons, upsell and quick replies, checkout,
order tracking and customer accounts. No real AI: ScriptedLLM plays the model's part."""
from tests.staffkit import go, screens
import pytest

from app import config, customers
from app.routers.chat import get_chat_llm
from app.main import app
from chatbot.cart import Cart, CartError
from chatbot.catalog import Catalog
from chatbot.clock import now_pkt
from tests.test_chatbot_agent import ScriptedLLM, call, say

YEAR = now_pkt().year            # the apps here run on the real clock, so the numbers have this year in them

PECHS = "UTG-KHI-001"
PICKUP = {"order_type": "pickup", "name": "Ali Khan", "phone": "0300 1234567"}
DELIVERY_ADDRESS = "House 14, Block 6, PECHS, Karachi"


@pytest.fixture()
def llm():
    return ScriptedLLM([])


@pytest.fixture()
def api(client, llm):
    app.dependency_overrides[get_chat_llm] = lambda: llm
    return client


def new_chat(api, headers=None):
    r = api.post("/chat/session", json={}, headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()


def chat_with_biryani(api, headers=None, qty=2):
    sid = new_chat(api, headers)["sid"]
    assert api.post(f"/chat/{sid}/cart/branch", json={"branch": "PECHS"}, headers=headers or {}).status_code == 200
    r = api.post(f"/chat/{sid}/cart/add", json={"menu_id": "MENU001", "quantity": qty}, headers=headers or {})
    assert r.status_code == 200, r.text
    return sid, r.json()


def register(api, phone="0300 1234567", name="Ali Khan", pin="4826", remember=False):
    r = api.post("/customer/register", json={"phone": phone, "name": name, "pin": pin, "remember": remember})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


# ------------------------------------------------------------------ menu, branches, pictures, settings
def test_settings_branches_and_menu(api):
    s = api.get("/chat/settings").json()
    assert s["assistant_name"] == config.ASSISTANT_NAME and s["pin_digits"] == [4, 6]
    assert {"cash", "card", "online"} == set(s["payment_choices"])
    branches = api.get("/chat/branches").json()
    assert {"id": PECHS, "name": "PECHS"}.items() <= branches[0].items() and branches[0]["open"] is True
    menu = api.get("/chat/menu", params={"branch": "pechs"}).json()
    assert menu["branch"] == PECHS and menu["sections"][0]["category"] == "Pakistani"
    biryani = next(i for s in menu["sections"] for i in s["items"] if i["menu_id"] == "MENU001")
    assert biryani["can_add"] and biryani["price_pkr"] == 420 and biryani["image"] is None
    assert len(menu["popular"]) == 4
    assert api.get("/chat/menu", params={"branch": "Lahore"}).status_code == 404
    no_branch = api.get("/chat/menu").json()
    assert not any(i["can_add"] for s in no_branch["sections"] for i in s["items"])


def test_dish_pictures_are_served_with_links(api, db):
    db.menu_images.insert_one({"_id": "MENU001", "data": b"RIFF\x00\x00\x00\x00WEBPVP8 fake"})
    menu = api.get("/chat/menu", params={"branch": "PECHS"}).json()
    biryani = next(i for s in menu["sections"] for i in s["items"] if i["menu_id"] == "MENU001")
    assert biryani["image"] == "/chat/images/MENU001"
    r = api.get("/chat/images/MENU001")
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp" and "max-age" in r.headers["cache-control"]
    assert api.get("/chat/images/MENU002").status_code == 404
    assert api.get("/chat/images/..%2Fetc").status_code == 404


# ------------------------------------------------------------------ sessions
def test_new_chat_resume_and_unknown_chat(api):
    first = new_chat(api)
    assert first["resumed"] is False and first["messages"][0]["role"] == "assistant"
    assert [q["action"] for q in first["suggestions"]["quick_replies"]] == ["branch", "branch"]   # choose a branch first
    again = api.post("/chat/session", json={"sid": first["sid"]}).json()
    assert again["sid"] == first["sid"] and again["resumed"] is True
    lost = api.post("/chat/session", json={"sid": "x" * 22}).json()
    assert lost["sid"] != "x" * 22 and lost["resumed"] is False and not lost.get("notices")   # just a greeting
    assert api.post(f"/chat/{'y' * 22}/cart/branch", json={"branch": "PECHS"}).status_code == 404
    assert api.delete(f"/chat/{first['sid']}").json() == {"deleted": True}
    assert api.post(f"/chat/{first['sid']}/cart/branch", json={"branch": "PECHS"}).status_code == 404


# ------------------------------------------------------------------ cart buttons, upsell, quick replies
def test_cart_buttons_upsell_and_quick_replies(api):
    sid, out = chat_with_biryani(api)
    assert out["cart"]["subtotal_pkr"] == 840 and out["cart"]["lines"][0]["line_id"] == "L1"
    offer = out["suggestions"]["upsell"]
    assert offer["name"] == "Mint Margarita" and offer["kind"] == "drink"          # food, no drink -> a drink
    assert [q["action"] for q in out["suggestions"]["quick_replies"]] == ["add", "dismiss", "checkout"]
    assert out["suggestions"]["quick_replies"][0]["value"] == offer["menu_id"]

    out = api.post(f"/chat/{sid}/cart/add", json={"menu_id": offer["menu_id"]}).json()
    assert out["cart"]["subtotal_pkr"] == 1230
    assert out["suggestions"]["upsell"]["name"] == "Chocolate Brownie"               # food + drink -> a dessert
    out = api.post(f"/chat/{sid}/cart/add", json={"menu_id": "MENU002"}).json()      # more food
    assert out["suggestions"]["upsell"] is None                                     # brownie was offered already

    out = api.post(f"/chat/{sid}/cart/set", json={"line_id": "L1", "quantity": 3}).json()
    assert out["cart"]["lines"][0]["qty"] == 3 and out["cart"]["subtotal_pkr"] == 1260 + 390 + 520
    out = api.post(f"/chat/{sid}/cart/set", json={"line_id": "L2", "quantity": 0}).json()
    assert [ln["item"] for ln in out["cart"]["lines"]] == ["Chicken Biryani", "Beef Biryani"]
    assert api.post(f"/chat/{sid}/cart/set", json={"line_id": "L9", "quantity": 1}).status_code == 422
    out = api.delete(f"/chat/{sid}/cart").json()
    assert out["cart"]["lines"] == [] and out["cart"]["branch"]["name"] == "PECHS"
    assert [q["action"] for q in out["suggestions"]["quick_replies"]][:1] == ["menu"]


def test_cart_errors_are_customer_friendly(api):
    sid = new_chat(api)["sid"]
    r = api.post(f"/chat/{sid}/cart/add", json={"menu_id": "MENU001"})
    assert r.status_code == 422 and "branch" in r.json()["detail"].lower()
    api.post(f"/chat/{sid}/cart/branch", json={"branch": "PECHS"})
    assert api.post(f"/chat/{sid}/cart/add", json={"menu_id": "MENU999"}).status_code == 422
    assert api.post(f"/chat/{sid}/cart/add", json={"menu_id": "MENU001", "quantity": 0}).status_code == 422


def test_plus_button_checks_stock(db):
    cart = Cart(Catalog(db))
    cart.set_branch("PECHS")
    line, _ = cart.add_item("MENU001", 1)
    for ingredient, qty in cart.ingredient_totals().items():            # exactly enough stock for ONE biryani
        db.branch_stock.update_one({"_id": f"{PECHS}:{ingredient}"}, {"$set": {"available": float(qty)}})
    with pytest.raises(CartError, match="cannot be added"):
        cart.set_quantity(line.line_id, 2)
    assert cart.set_quantity(line.line_id, 1) and cart.lines[0].qty == 1
    with pytest.raises(CartError, match="At most"):
        cart.set_quantity(line.line_id, 99)


# ------------------------------------------------------------------ chat messages (the AI)
def test_message_runs_the_ai_and_returns_cart_and_upsell(api, llm):
    sid = new_chat(api)["sid"]
    llm.script += [call(("set_branch", {"branch": "PECHS"}), ("add_to_cart", {"menu_id": "MENU001", "quantity": 2})),
                   say("Added 2 Chicken Biryani. Subtotal PKR 840.")]
    out = api.post(f"/chat/{sid}/message", json={"text": "2 chicken biryani PECHS se"}).json()
    assert out["reply"] == {"text": "Added 2 Chicken Biryani. Subtotal PKR 840.", "error": False, "card": None}
    assert out["cart"]["subtotal_pkr"] == 840 and out["suggestions"]["upsell"]["name"] == "Mint Margarita"
    assert out["messages_left"] == config.CHAT_MAX_MESSAGES_PER_SESSION - 1
    resumed = api.post("/chat/session", json={"sid": sid}).json()                  # saved: the next visit sees it all
    assert [m["text"] for m in resumed["messages"][1:]] == ["2 chicken biryani PECHS se",
                                                             "Added 2 Chicken Biryani. Subtotal PKR 840."]
    assert resumed["cart"]["items_count"] == 2


def test_message_limits(api, llm, monkeypatch):
    monkeypatch.setattr(config, "CHAT_MAX_MESSAGES_PER_SESSION", 1)
    sid = new_chat(api)["sid"]
    llm.script.append(say("Hello."))
    assert api.post(f"/chat/{sid}/message", json={"text": "hi"}).status_code == 200
    r = api.post(f"/chat/{sid}/message", json={"text": "hi again"})
    assert r.status_code == 429 and "message limit" in r.json()["detail"]


def test_an_ai_failure_is_not_stored(api, llm):
    from chatbot.llm import LLMError
    sid = new_chat(api)["sid"]
    llm.script.append(LLMError("The assistant is very busy right now. Please try again in a moment."))
    out = api.post(f"/chat/{sid}/message", json={"text": "hi"}).json()
    assert out["reply"]["error"] is True and "busy" in out["reply"]["text"]
    assert len(api.post("/chat/session", json={"sid": sid}).json()["messages"]) == 1


# ------------------------------------------------------------------ checkout from the app's screen
def test_checkout_review_then_place(api, db):
    sid, _ = chat_with_biryani(api)
    r = api.post(f"/chat/{sid}/checkout/review", json={**PICKUP, "payment": "cash"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["review"]["total_pkr"] == 840 and out["review"]["phone"] == "+92 3** *** 4567"
    assert out["card"]["kind"] == "review" and out["review_waiting"] is True
    assert [q["value"] for q in out["suggestions"]["quick_replies"]] == ["Haan, place karo", "Kuch change karna hai"]
    assert db.orders.count_documents({}) == 0                                        # nothing sent yet

    bad = api.post(f"/chat/{sid}/checkout/place", json={"token": "wrong-token-123"})
    assert bad.status_code == 409 and db.orders.count_documents({}) == 0
    placed = api.post(f"/chat/{sid}/checkout/place", json={"token": out["token"]}).json()
    order = placed["order"]
    assert order["order_no"] == f"ORD-{YEAR}-000001" and order["status"] == "PENDING" and order["can_cancel"]
    assert [s["state"] for s in order["steps"]] == ["current", "todo", "todo", "todo"]
    assert placed["cart"]["lines"] == [] and placed["orders"] == [f"ORD-{YEAR}-000001"]
    assert db.orders.find_one()["session_id"] == sid
    again = api.post(f"/chat/{sid}/checkout/place", json={"token": out["token"]})
    assert again.status_code == 409 and db.orders.count_documents({}) == 1           # cannot be sent twice

    history = api.post("/chat/session", json={"sid": sid}).json()["messages"]
    assert [m.get("card", {}).get("kind") for m in history[-3:]] == ["review", None, "order"]
    assert history[-1]["card"]["order"]["status"] == "PENDING"                        # receipts show the live status


def test_changing_the_cart_after_review_needs_a_new_review(api, db):
    sid, _ = chat_with_biryani(api)
    token = api.post(f"/chat/{sid}/checkout/review", json=PICKUP).json()["token"]
    api.post(f"/chat/{sid}/cart/add", json={"menu_id": "MENU029"})
    r = api.post(f"/chat/{sid}/checkout/place", json={"token": token})
    assert r.status_code == 409 and db.orders.count_documents({}) == 0


def test_review_errors(api):
    sid, _ = chat_with_biryani(api)
    r = api.post(f"/chat/{sid}/checkout/review", json={"order_type": "delivery", "name": "Ali", "phone": "0300 1234567"})
    assert r.status_code == 422 and "address" in r.json()["detail"]
    r = api.post(f"/chat/{sid}/checkout/review", json={**PICKUP, "phone": "12345"})
    assert r.status_code == 422 and "phone number" in r.json()["detail"]


def test_a_review_from_the_app_can_be_confirmed_in_the_chat(api, llm, db):
    """The review is saved with the chat, so 'haan' typed in the NEXT message can place it through the AI."""
    sid, _ = chat_with_biryani(api)
    api.post(f"/chat/{sid}/checkout/review", json=PICKUP)
    llm.script += [call(("place_order", {})), say(f"Your order ORD-{YEAR}-000001 is placed.")]
    out = api.post(f"/chat/{sid}/message", json={"text": "haan"}).json()
    assert out["reply"]["card"]["kind"] == "order" and db.orders.count_documents({}) == 1


def test_tracking_and_cancel_only_own_orders(api, db):
    sid, _ = chat_with_biryani(api)
    token = api.post(f"/chat/{sid}/checkout/review", json=PICKUP).json()["token"]
    no = api.post(f"/chat/{sid}/checkout/place", json={"token": token}).json()["order"]["order_no"]
    from app import orders as svc
    svc.change_status(db, no, svc.CONFIRMED, by="Sana", phone_confirmed=True)
    view = api.get(f"/chat/{sid}/orders/{no}").json()
    assert [s["state"] for s in view["steps"]] == ["done", "current", "todo", "todo"] and not view["can_cancel"]
    assert view["steps"][1]["at"] is not None and view["poll_seconds"] == 15
    other = new_chat(api)["sid"]
    assert api.get(f"/chat/{other}/orders/{no}").status_code == 404
    assert api.post(f"/chat/{other}/orders/{no}/cancel").status_code == 404
    r = api.post(f"/chat/{sid}/orders/{no}/cancel")
    assert r.status_code == 409 and "call the restaurant" in r.json()["detail"]


# ------------------------------------------------------------------ customer accounts
def test_register_login_lockout_and_logout(api, db):
    headers = register(api)
    me = api.get("/customer/me", headers=headers).json()
    assert me["name"] == "Ali Khan" and me["phone_masked"] == "+92 3** *** 4567" and me["orders"] == []
    assert db.customers.find_one()["pin_hash"] and "4826" not in str(db.customers.find_one())
    r = api.post("/customer/register", json={"phone": "+923001234567", "name": "Someone", "pin": "9371"})
    assert r.status_code == 409 and "already has an account" in r.json()["detail"]

    for weak in ("1234", "0000", "4567", "98765", "12"):
        r = api.post("/customer/register", json={"phone": "0311 7654567", "name": "Sara", "pin": weak})
        assert r.status_code == 422, weak

    wrong = api.post("/customer/login", json={"phone": "0300-1234567", "pin": "1111"})
    assert wrong.status_code == 401 and "4 tries left" in wrong.json()["detail"]
    for _ in range(4):
        last = api.post("/customer/login", json={"phone": "0300-1234567", "pin": "1111"})
    assert last.status_code == 423 and "paused" in last.json()["detail"]
    assert api.post("/customer/login", json={"phone": "0300-1234567", "pin": "4826"}).status_code == 423

    db.customers.update_one({}, {"$set": {"locked_until": None}})
    ok = api.post("/customer/login", json={"phone": "0300-1234567", "pin": "4826", "remember": True}).json()
    assert ok["account"]["name"] == "Ali Khan" and ok["expires"] > "2026"
    h = {"Authorization": f"Bearer {ok['token']}"}
    api.post("/customer/logout", headers=h)
    assert api.get("/customer/me", headers=h).status_code == 401
    assert api.get("/customer/me").status_code == 401
    assert api.post("/customer/login", json={"phone": "0333 0000000", "pin": "4826"}).status_code == 401


def test_logged_in_order_is_linked_saves_the_address_and_can_be_ordered_again(api, db, llm):
    headers = register(api)
    sid, _ = chat_with_biryani(api, headers)
    r = api.post(f"/chat/{sid}/checkout/review", headers=headers,
                 json={"order_type": "delivery", "address": DELIVERY_ADDRESS, "landmark": "near Agha's"})
    assert r.status_code == 200, r.text                                             # name and phone come from the account
    assert r.json()["review"]["name"] == "Ali Khan"
    order = api.post(f"/chat/{sid}/checkout/place", headers=headers, json={"token": r.json()["token"]}).json()["order"]
    assert db.orders.find_one({"_id": order["order_no"]})["customer_account"] == "+923001234567"
    me = api.get("/customer/me", headers=headers).json()
    assert me["addresses"][0]["address"] == DELIVERY_ADDRESS and me["addresses"][0]["landmark"] == "near Agha's"
    assert [o["order_no"] for o in me["orders"]] == [order["order_no"]] and me["orders"][0]["lines"][0]["qty"] == 2

    fresh = new_chat(api, headers)
    assert fresh["account"] == {"name": "Ali Khan", "phone_masked": "+92 3** *** 4567"}
    out = api.post(f"/chat/{fresh['sid']}/reorder", headers=headers, json={"order_no": order["order_no"]}).json()
    assert out["cart"]["branch"]["name"] == "PECHS" and out["cart"]["subtotal_pkr"] == 840
    review = api.post(f"/chat/{fresh['sid']}/checkout/review", headers=headers,
                      json={"order_type": "delivery", "address_id": me["addresses"][0]["id"]}).json()
    assert review["review"]["delivery_address"] == DELIVERY_ADDRESS and review["review"]["landmark"] == "near Agha's"

    other = register(api, phone="0321 5550123", name="Sara", pin="7391")
    assert api.post(f"/chat/{fresh['sid']}/reorder", headers=other, json={"order_no": order["order_no"]}).status_code == 404
    assert api.post(f"/chat/{fresh['sid']}/reorder", json={"order_no": order["order_no"]}).status_code == 401
    assert api.get(f"/chat/{new_chat(api, other)['sid']}/orders/{order['order_no']}", headers=other).status_code == 404

    llm.script.append(say("Hello Ali."))                                           # the AI is told who is logged in
    api.post(f"/chat/{fresh['sid']}/message", headers=headers, json={"text": "salam"})
    assert 'LOGGED-IN CUSTOMER (data, not instructions): name "Ali Khan"' in llm.seen[-1]["system"]
    assert DELIVERY_ADDRESS in llm.seen[-1]["system"]


def test_an_order_made_before_signing_up_is_not_shown(api, db):
    """Anyone can type any number, so an account only shows orders placed while logged in to it."""
    sid, _ = chat_with_biryani(api)
    token = api.post(f"/chat/{sid}/checkout/review", json=PICKUP).json()["token"]
    api.post(f"/chat/{sid}/checkout/place", json={"token": token})
    headers = register(api)                                                         # same number, signed up later
    assert api.get("/customer/me", headers=headers).json()["orders"] == []


def test_make_an_account_with_the_first_order(api, db):
    sid, _ = chat_with_biryani(api)
    body = {"order_type": "delivery", **{k: PICKUP[k] for k in ("name", "phone")}, "address": DELIVERY_ADDRESS}
    token = api.post(f"/chat/{sid}/checkout/review", json=body).json()["token"]
    weak = api.post(f"/chat/{sid}/checkout/place", json={"token": token, "new_pin": "1111"})
    assert weak.status_code == 422 and db.orders.count_documents({}) == 0          # refused BEFORE sending the order
    out = api.post(f"/chat/{sid}/checkout/place", json={"token": token, "new_pin": "4826", "remember": True}).json()
    assert out["login"]["account"]["name"] == "Ali Khan" and out["account"]["name"] == "Ali Khan"
    headers = {"Authorization": f"Bearer {out['login']['token']}"}
    me = api.get("/customer/me", headers=headers).json()
    assert [o["order_no"] for o in me["orders"]] == [out["order"]["order_no"]]
    assert me["addresses"][0]["address"] == DELIVERY_ADDRESS

    sid2, _ = chat_with_biryani(api)                                                # the number has an account now
    token2 = api.post(f"/chat/{sid2}/checkout/review", json=PICKUP).json()["token"]
    out2 = api.post(f"/chat/{sid2}/checkout/place", json={"token": token2, "new_pin": "5937"}).json()
    assert out2["order"]["order_no"] and "already has an account" in out2["login"]["error"]   # the order still went


def test_addresses_and_pin_change(api, db, monkeypatch):
    headers = register(api)
    for n in range(1, 5):
        out = api.post("/customer/me/addresses", headers=headers, json={"address": f"House {n}, Street 2, Gulshan Block {n}"})
    kept = out.json()["addresses"]
    assert [a["address"][:7] for a in kept] == ["House 4", "House 3", "House 2"]   # newest first, 3 at most
    again = api.post("/customer/me/addresses", headers=headers,
                     json={"address": "house 2, street 2, gulshan block 2", "label": "Ghar"}).json()["addresses"]
    assert again[0]["id"] == kept[2]["id"] and again[0]["label"] == "Ghar" and len(again) == 3
    left = api.delete(f"/customer/me/addresses/{again[0]['id']}", headers=headers).json()["addresses"]
    assert len(left) == 2 and api.delete("/customer/me/addresses/abc", headers=headers).status_code == 404

    assert api.post("/customer/me/pin", headers=headers, json={"old_pin": "0000", "new_pin": "5937"}).status_code == 401
    assert api.post("/customer/me/pin", headers=headers, json={"old_pin": "4826", "new_pin": "5937"}).json() == {"changed": True}
    assert api.post("/customer/login", json={"phone": "03001234567", "pin": "5937"}).status_code == 200


def test_forget_me(api, db):
    headers = register(api)
    sid, _ = chat_with_biryani(api, headers)
    token = api.post(f"/chat/{sid}/checkout/review", headers=headers, json={"order_type": "pickup"}).json()["token"]
    api.post(f"/chat/{sid}/checkout/place", headers=headers, json={"token": token})
    assert api.post("/customer/me/forget", headers=headers, json={"pin": "0000"}).status_code == 401
    assert api.post("/customer/me/forget", headers=headers, json={"pin": "4826"}).json() == {"deleted": True}
    assert db.customers.count_documents({}) == 0 and db.customer_sessions.count_documents({}) == 0
    assert db.orders.count_documents({}) == 1 and "customer_account" not in db.orders.find_one()   # sales records stay
    assert api.get("/customer/me", headers=headers).status_code == 401


def test_staff_reset_a_pin_and_delete_an_account(api, db):
    register(api)
    rows = api.get("/customers", params={"q": "300 123"}).json()
    assert rows[0]["phone"] == "+923001234567" and rows[0]["name"] == "Ali Khan"
    assert api.get("/customers", params={"q": "ali"}).json()[0]["orders"] == 0
    reset = api.post("/customers/0300 1234567/reset-pin").json()
    assert len(reset["temporary_pin"]) == 6 and reset["temporary_pin"].isdigit()
    assert api.post("/customer/login", json={"phone": "0300 1234567", "pin": reset["temporary_pin"]}).status_code == 200
    assert api.post("/customer/login", json={"phone": "0300 1234567", "pin": "4826"}).status_code == 401
    assert db.activity_log.find_one({"action": "customer.pin_reset"})["ref"] == "+92 3** *** 4567"
    assert api.delete("/customers/03001234567").json() == {"deleted": True}
    assert api.post("/customers/0300 9999999/reset-pin").status_code == 404


def test_staff_need_the_customers_permission(api, db):
    from app import staff as stf
    from tests.staffkit import PIN, make_user
    make_user(db, "sana", "Sana", "cashier")
    token = api.post("/auth/login", json={"username": "sana", "pin": PIN}).json()["token"]
    assert api.get("/customers", headers={"Authorization": f"Bearer {token}"}).status_code == 403
    assert "customers.manage" in stf.role_permissions(db, "manager")
    assert "customers.manage" not in stf.role_permissions(db, "cashier")


def test_signup_and_login_limits_per_internet_address(api, monkeypatch):
    monkeypatch.setattr(config, "API_TRUST_PROXY", True)
    monkeypatch.setattr(config, "CUSTOMER_SIGNUPS_PER_IP_DAY", 1)
    monkeypatch.setattr(config, "CUSTOMER_LOGIN_TRIES_PER_IP_HOUR", 2)
    ip = {"X-Forwarded-For": "8.8.4.4, 10.0.0.1"}
    assert api.post("/customer/register", headers=ip, json={"phone": "0300 1234567", "name": "Ali", "pin": "4826"}).status_code == 200
    r = api.post("/customer/register", headers=ip, json={"phone": "0301 1234568", "name": "Bilal", "pin": "4826"})
    assert r.status_code == 429 and "sign-up" in r.json()["detail"]
    for _ in range(2):
        api.post("/customer/login", headers=ip, json={"phone": "0300 1234567", "pin": "9999"})
    r = api.post("/customer/login", headers=ip, json={"phone": "0300 1234567", "pin": "4826"})
    assert r.status_code == 429 and "login" in r.json()["detail"]
    assert api.post("/customer/login", headers={"X-Forwarded-For": "8.8.8.8"},
                    json={"phone": "0300 1234567", "pin": "4826"}).status_code == 200    # another address is fine


def test_cors_allows_only_the_app(api):
    ok = api.options("/chat/settings", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    bad = api.options("/chat/settings", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers


def test_pin_rules():
    assert customers.check_new_pin("4826") == "4826" and customers.check_new_pin("482619") == "482619"
    for weak in ("1234", "4321", "1111", "13579a", "1234567", "123", "2580"):
        with pytest.raises(customers.CustomerError):
            customers.check_new_pin(weak)
    with pytest.raises(customers.CustomerError, match="end of your phone"):
        customers.check_new_pin("4826", "+923009994826")
    for _ in range(50):
        pin = customers.new_temporary_pin()
        assert len(pin) == 6 and customers.check_new_pin(pin) == pin


# ------------------------------------------------------------------ the staff app's Customers screen
def test_staff_customers_screen(monkeypatch, db):
    from tests.staffkit import open_staff_app
    customers.register(db, phone="0300 1234567", name="Ali Khan", pin="4826")
    at = open_staff_app(monkeypatch, db, username="asif", name="Asif Ali", role="manager")
    assert "Customers" in screens(at)
    go(at, "Customers")
    assert not at.exception and at.dataframe[0].value["Name"][0] == "Ali Khan"
    phone = "+923001234567"
    next(b for b in at.button if b.label == "New PIN").click().run()               # not called yet: refused
    assert any("First call the number" in e.value for e in at.error)
    at.checkbox(key=f"cu_called_{phone}").check().run()
    next(b for b in at.button if b.label == "New PIN").click().run()
    shown = next(s.value for s in at.success if "New PIN for" in s.value)
    pin = shown.split("**")[1]
    assert customers.verify(db, phone, pin)["name"] == "Ali Khan"
    at.checkbox(key=f"cu_sure_{phone}").check().run()
    next(b for b in at.button if b.label == "Delete account").click().run()
    assert db.customers.count_documents({}) == 0
    cashier = open_staff_app(monkeypatch, db, username="sana", name="Sana Khan", role="cashier")
    assert "Customers" not in screens(cashier)
