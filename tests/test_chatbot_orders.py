"""Ordering through the chatbot (review -> confirm in a later message -> place), the customer page and the staff app."""
from tests.staffkit import go, header, screens, title
from datetime import datetime
from pathlib import Path

import pytest

from app import config
from app import orders as svc
from chatbot import factory
from chatbot.agent import ChatAgent
from chatbot.clock import PKT, now_pkt
from chatbot.sessions import SessionStore
from chatbot.tools import ORDER_TOOL_NAMES, ToolBox
from tests.test_chatbot_agent import ScriptedLLM, call, say

YEAR = now_pkt().year            # the apps here run on the real clock, so the numbers have this year in them

ROOT = Path(__file__).resolve().parents[1]
NOON = datetime(2026, 11, 17, 15, 0, tzinfo=PKT)
PICKUP = {"order_type": "pickup", "customer_name": "Ali Khan", "phone": "0300 1234567"}


@pytest.fixture()
def tb(db):
    box = ToolBox(db, now_fn=lambda: NOON, session_id="session-abcdefgh12345")
    box.cart.set_branch("PECHS")
    box.cart.add_item("MENU001", 2)
    return box


# ------------------------------------------------------------------ tools
def test_review_shows_a_masked_summary_and_sends_nothing(tb, db):
    out = tb.call("review_order", PICKUP)
    assert out["status"] == "NOT SENT YET" and out["review"]["total_pkr"] == 840
    assert out["review"]["phone"] == "+92 3** *** 4567" and "1234567" not in str(out["review"]["phone"])
    assert out["review"]["items"] == ["2 x Chicken Biryani = PKR 840"]
    assert db.orders.count_documents({}) == 0


def test_place_order_needs_a_review_and_a_new_customer_message(tb, db):
    assert "no reviewed order" in tb.call("place_order")["error"]
    tb.call("review_order", PICKUP)
    assert "not confirmed yet" in tb.call("place_order")["error"]                # same turn as the review: refused
    assert db.orders.count_documents({}) == 0
    tb.turn += 1                                                                  # the customer replied "yes"
    out = tb.call("place_order")
    assert out["placed"] and out["order"]["order_no"] == "ORD-2026-000001"
    assert out["order"]["status_text"] == "Waiting for the restaurant to accept"
    assert tb.orders == ["ORD-2026-000001"] and tb.cart.lines == [] and tb.review is None
    saved = db.orders.find_one({"_id": "ORD-2026-000001"})
    assert saved["session_id"] == "session-abcdefgh12345" and saved["source"] == "chat"
    assert "no reviewed order" in tb.call("place_order")["error"]                # cannot be sent twice


def test_changing_the_cart_after_the_review_requires_a_new_review(tb, db):
    tb.call("review_order", PICKUP)
    tb.cart.add_item("MENU001", 1)
    tb.turn += 1
    assert "cart changed" in tb.call("place_order")["error"] and db.orders.count_documents({}) == 0


def test_review_errors_are_explained_to_the_model(tb):
    assert "mobile number is needed" in tb.call("review_order", {"order_type": "delivery", "customer_name": "Ali"})["error"]
    tb.cart.clear()
    assert "cart is empty" in tb.call("review_order", PICKUP)["error"]


def test_my_orders_and_cancel(tb, db):
    tb.call("review_order", PICKUP)
    tb.turn += 1
    no = tb.call("place_order")["order"]["order_no"]
    assert tb.call("my_orders")["orders"][0]["status"] == "PENDING"
    assert "placed in this chat" in tb.call("cancel_order", {"order_no": "ORD-2026-000777"})["error"]
    assert tb.call("cancel_order", {"order_no": no})["order"]["status"] == "CANCELLED"
    other = ToolBox(db, now_fn=lambda: NOON)
    assert other.call("my_orders")["orders"] == []


def test_ordering_can_be_switched_off(db, monkeypatch):
    monkeypatch.setattr(config, "ORDERS_ENABLED", False)
    box = ToolBox(db)
    assert not ORDER_TOOL_NAMES & {s["name"] for s in box.specs()}
    assert "Unknown tool" in box.call("place_order")["error"]
    agent = ChatAgent(ScriptedLLM([]), box)
    assert "cannot be placed in this chat" in agent.system_prompt()


# ------------------------------------------------------------------ agent
def test_full_chat_flow_the_model_cannot_skip_the_confirmation(db):
    llm = ScriptedLLM([
        call(("set_branch", {"branch": "PECHS"}), ("add_to_cart", {"menu_id": "MENU001", "quantity": 2}),
             ("review_order", PICKUP), ("place_order", {})),                    # the model tries to rush
        say("Here is your order: 2 x Chicken Biryani, PKR 840. Shall I place it?"),
        call(("place_order", {})),
        say("Your order ORD-2026-000001 is placed and waiting for the restaurant to accept it."),
    ])
    agent = ChatAgent(llm, ToolBox(db, now_fn=lambda: NOON))
    first = agent.chat("2 chicken biryani for pickup from PECHS, I'm Ali Khan 0300 1234567")
    assert "not confirmed yet" in first.tool_log[-1]["result"]["error"] and db.orders.count_documents({}) == 0
    second = agent.chat("yes, place it")
    assert second.tool_log[0]["result"]["placed"] and db.orders.count_documents({}) == 1
    assert "ORD-2026-000001" in agent.system_prompt()                              # the model knows its orders


def test_order_numbers_survive_a_resume_but_a_pending_review_does_not(db):
    agent = ChatAgent(ScriptedLLM([]), ToolBox(db))
    agent.toolbox.orders = ["ORD-2026-000001"]
    agent.toolbox.review = {"token": "x", "turn": 0, "cart": "{}", "details": {}}
    state = agent.export_state()
    assert state["orders"] == ["ORD-2026-000001"] and "review" not in state
    fresh = ChatAgent(ScriptedLLM([]), ToolBox(db))
    fresh.import_state({**state, "orders": state["orders"] + ["DROP TABLE", 5]})
    assert fresh.toolbox.orders == ["ORD-2026-000001"] and fresh.toolbox.review is None
    fresh.reset()
    assert fresh.toolbox.orders == []


# ------------------------------------------------------------------ customer page
def test_customer_page_shows_the_order_status_in_the_sidebar(monkeypatch, db):
    from streamlit.testing.v1 import AppTest
    llm = ScriptedLLM([
        call(("set_branch", {"branch": "PECHS"}), ("add_to_cart", {"menu_id": "MENU001", "quantity": 2}),
             ("review_order", PICKUP)),
        say("2 x Chicken Biryani, PKR 840, pickup. Shall I place this order?"),
        call(("place_order", {})),
        say(f"Order ORD-{YEAR}-000001 is placed."),
    ])
    monkeypatch.setattr(factory, "build_agent", lambda: ChatAgent(llm, ToolBox(db)))
    monkeypatch.setattr(factory, "build_store", lambda: SessionStore(db))
    monkeypatch.setenv("MIN_SECONDS_BETWEEN_MESSAGES", "0")       # the test types faster than the anti-spam pause allows
    at = AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=30).run()
    at.chat_input[0].set_value("2 biryani pickup, Ali Khan 03001234567").run()
    assert "Not ordered yet" in " ".join(c.value for c in at.sidebar.caption)
    at.chat_input[0].set_value("yes").run()
    assert not at.exception
    sidebar = " ".join(m.value for m in at.sidebar.markdown)
    assert f"ORD-{YEAR}-000001" in sidebar and "Waiting for the restaurant to accept" in sidebar
    order = db.orders.find_one({"_id": f"ORD-{YEAR}-000001"})
    assert order["session_id"] == at.session_state.sid                           # linked to this chat
    svc.change_status(db, f"ORD-{YEAR}-000001", svc.CONFIRMED, phone_confirmed=True)   # a first chat order: staff called
    at.sidebar.button(key="refresh_orders").click().run()
    assert "Accepted, being prepared" in " ".join(m.value for m in at.sidebar.markdown)


# ------------------------------------------------------------------ staff app
def staff(monkeypatch, db, code=""):
    from tests.staffkit import open_staff_app
    return open_staff_app(monkeypatch, db, code=code)


def test_staff_app_moves_an_order_from_new_to_completed(monkeypatch, db):
    no = svc.create_order(db, branch="PECHS", items=[{"menu_id": "MENU001", "quantity": 2}], note="Extra raita", **PICKUP)["order_no"]
    at = staff(monkeypatch, db)
    assert not at.exception and "New orders" in title(at) and "PECHS" in header(at)
    assert any(no in m.value for m in at.markdown) and any("Extra raita" in w.value for w in at.warning)
    at.button(key=f"{no}_CONFIRMED").click().run()
    assert db.orders.find_one({"_id": no})["status"] == "CONFIRMED"
    assert db.orders.find_one({"_id": no})["status_history"][-1]["by"] == "Test Admin"

    go(at, "Kitchen")
    assert any("2 × Chicken Biryani" in c.value for c in at.caption)               # still-to-make list
    at.button(key=f"{no}_READY").click().run()
    go(at, "Pickup & delivery")
    at.button(key=f"{no}_COMPLETED").click().run()
    assert db.orders.find_one({"_id": no})["status"] == "COMPLETED"
    go(at, "Today")
    assert not at.exception and at.metric[1].value == "1"


def test_staff_app_reject_needs_a_reason_choice_and_records_it(monkeypatch, db):
    no = svc.create_order(db, branch="PECHS", items=[{"menu_id": "MENU001"}], **PICKUP)["order_no"]
    at = staff(monkeypatch, db)
    at.selectbox(key=f"{no}_REJECTED_reason_choice").set_value("Kitchen too busy").run()
    at.button(key=f"{no}_REJECTED_go").click().run()
    order = db.orders.find_one({"_id": no})
    assert order["status"] == "REJECTED" and order["status_history"][-1]["note"] == "Kitchen too busy"


def test_staff_app_access_code_guards_the_first_run_setup(monkeypatch, db):
    from tests.staffkit import open_staff_app
    at = open_staff_app(monkeypatch, db, code="4321", login=False)
    assert not at.title or at.title[0].value.startswith("🧑‍🍳")
    at.text_input[0].set_value("nope").run()
    assert at.error and "Incorrect" in at.error[0].value
    at.text_input[0].set_value("4321").run()
    assert "first-time setup" in at.title[-1].value
