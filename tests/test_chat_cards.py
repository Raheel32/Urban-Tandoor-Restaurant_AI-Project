"""Menu cards, order pictures (review + receipt) and the Add button in the customer chat."""
from pathlib import Path

from app import orders as svc
from app.images import ImageWriter, placeholder_image
from chatbot import cards, factory
from chatbot.agent import ChatAgent
from chatbot.catalog import Catalog
from chatbot.sessions import SessionStore
from chatbot.tools import ToolBox
from chatbot.clock import now_pkt
from tests.test_chatbot_agent import ScriptedLLM, call, say

YEAR = now_pkt().year            # the apps here run on the real clock, so the numbers have this year in them

ROOT = Path(__file__).resolve().parents[1]
PICKUP = {"order_type": "pickup", "customer_name": "Ali Khan", "phone": "0300 1234567"}


# ------------------------------------------------------------------ the menu
def test_menu_sections_follow_the_branch(db):
    catalog = Catalog(db)
    without = cards.menu_sections(catalog, db, None)
    assert [s["category"] for s in without][:2] == ["Pakistani", "BBQ"]                 # menu order
    assert sum(len(s["items"]) for s in without) == 118 and not any(i["can_add"] for s in without for i in s["items"])
    pechs = cards.menu_sections(catalog, db, "UTG-KHI-001")
    biryani = next(i for s in pechs for i in s["items"] if i["name"] == "Chicken Biryani")
    assert biryani["price_pkr"] == 420 and biryani["can_add"] and biryani["veg"] is False
    first = pechs[0]["items"]
    assert first[0]["can_add"]                                                           # orderable dishes first
    assert {i["status"] for s in pechs for i in s["items"]} >= {"AVAILABLE", "DISABLED"}
    assert cards.find_category(pechs, "bbq") == "BBQ" and cards.find_category(pechs, "pizza") == "Pizza & Italian"
    assert cards.find_category(pechs, "sushi") is None
    overview = cards.menu_overview(pechs)
    assert overview[0]["category"] == "Pakistani" and overview[0]["dishes"] == 22 and overview[0]["from_pkr"] > 0


def test_sold_out_dishes_cannot_be_added_from_the_menu(db):
    db.branch_stock.update_many({"branch_id": "UTG-KHI-001", "ingredient_id": "ING004"}, {"$set": {"available": 0}})
    pechs = cards.menu_sections(Catalog(db), db, "UTG-KHI-001")
    karahi = next(i for s in pechs for i in s["items"] if i["name"] == "Mutton Karahi")
    assert karahi["status"] == "OUT_OF_STOCK" and karahi["note"] == "Sold out" and not karahi["can_add"]


def test_show_menu_tool_gives_the_model_a_short_overview(db):
    tb = ToolBox(db)
    out = tb.call("show_menu", {})
    assert out["shown"] and out["category"] is None and "branch_note" in out
    assert len(out["categories"]) == 8 and "items" not in str(out["categories"][0])   # no 118-dish list for the model
    tb.call("set_branch", {"branch": "PECHS"})
    assert tb.call("show_menu", {"category": "bbq"})["category"] == "BBQ"
    bad = tb.call("show_menu", {"category": "sushi"})
    assert "error" in bad and "Pakistani" in bad["categories"]


# ------------------------------------------------------------------ which card goes under an answer
def test_cards_follow_what_the_tools_did(db):
    tb = ToolBox(db)
    assert cards.card_for_turn([{"tool": "show_menu", "result": tb.call("show_menu", {"category": "Desserts"})}]) == \
        {"kind": "menu", "category": "Desserts"}
    tb.call("set_branch", {"branch": "PECHS"})
    tb.call("add_to_cart", {"menu_id": "MENU001", "quantity": 2})
    review = tb.call("review_order", PICKUP)
    card = cards.card_for_turn([{"tool": "review_order", "result": review}], tb.cart.summary())
    assert card["kind"] == "review" and card["lines"][0]["menu_id"] == "MENU001" and card["lines"][0]["qty"] == 2
    assert card["total_pkr"] == 840
    failed = {"tool": "place_order", "result": {"error": "The customer has not confirmed yet."}}
    assert cards.card_for_turn([failed]) is None                                         # no receipt without an order
    tb.turn += 1
    placed = tb.call("place_order", {})
    assert cards.card_for_turn([{"tool": "review_order", "result": review}, {"tool": "place_order", "result": placed}],
                               tb.cart.summary()) == {"kind": "order", "order_no": placed["order"]["order_no"]}


def test_saved_cards_are_checked_when_a_chat_is_restored():
    assert cards.clean_card({"kind": "order", "order_no": "ORD-2026-000001"}) == {"kind": "order", "order_no": "ORD-2026-000001"}
    assert cards.clean_card({"kind": "order", "order_no": "DROP TABLE"}) is None
    assert cards.clean_card({"kind": "hack"}) is None and cards.clean_card("x") is None
    review = cards.clean_card({"kind": "review", "lines": [{"item": "Chicken Biryani", "qty": "2", "line_total_pkr": 840,
                                                           "menu_id": "MENU001", "evil": "x"}], "total_pkr": 840})
    assert review["lines"][0] == {"menu_id": "MENU001", "item": "Chicken Biryani", "qty": 2, "size": "", "add_ons": [],
                                  "line_total_pkr": 840.0} and review["total_pkr"] == 840


def test_the_agent_keeps_the_card_with_the_answer_and_after_a_restore(db):
    llm = ScriptedLLM([call(("show_menu", {"category": "BBQ"})), say("Here is our menu: tap a category below.")])
    agent = ChatAgent(llm, ToolBox(db))
    reply = agent.chat("show me the menu")
    assert reply.card == {"kind": "menu", "category": "BBQ"}
    saved = agent.export_state()
    assert saved["transcript"][-1]["card"] == {"kind": "menu", "category": "BBQ"}
    fresh = ChatAgent(ScriptedLLM([]), ToolBox(db))
    fresh.import_state(saved)
    assert fresh.transcript[-1]["card"] == {"kind": "menu", "category": "BBQ"}


# ------------------------------------------------------------------ the chat page
def page(monkeypatch, db, script):
    from streamlit.testing.v1 import AppTest
    llm = ScriptedLLM(script)
    monkeypatch.setattr(factory, "build_agent", lambda: ChatAgent(llm, ToolBox(db)))
    monkeypatch.setattr(factory, "build_store", lambda: SessionStore(db))
    monkeypatch.setenv("MIN_SECONDS_BETWEEN_MESSAGES", "0")
    return AppTest.from_file(str(ROOT / "streamlit_app.py"), default_timeout=30).run()


def test_menu_card_with_pictures_and_add_buttons(monkeypatch, db):
    ImageWriter(db).put("MENU001", placeholder_image("Chicken Biryani", "Pakistani"), "placeholder")
    at = page(monkeypatch, db, [call(("set_branch", {"branch": "PECHS"}), ("show_menu", {})),
                                say("Here is our menu. Tap a category and press Add."),
                                call(("show_menu", {"category": "Desserts"})), say("Our desserts are below.")])
    at.chat_input[0].set_value("show me the menu").run()
    assert not at.exception and at.get("pills")                                       # the category buttons
    assert any("Chicken Biryani" in m.value for m in at.markdown) and len(at.get("image")) >= 1
    at.button(key="card2_add_MENU001").click().run()
    assert at.session_state.agent.cart.summary()["lines"][0]["item"] == "Chicken Biryani"
    assert any("Chicken Biryani" in m.value for m in at.sidebar.markdown)              # the cart shows it
    at.chat_input[0].set_value("desserts?").run()
    assert any("Menu shown here" in c.value for c in at.caption)                        # the older menu collapsed
    assert not at.exception


def test_review_and_receipt_show_each_dish_with_its_picture(monkeypatch, db):
    ImageWriter(db).put("MENU001", placeholder_image("Chicken Biryani", "Pakistani"), "placeholder")
    at = page(monkeypatch, db, [
        call(("set_branch", {"branch": "PECHS"}), ("add_to_cart", {"menu_id": "MENU001", "quantity": 2}),
             ("review_order", PICKUP)),
        say("2 x Chicken Biryani, PKR 840, pickup. Shall I place this order?"),
        call(("place_order", {})), say(f"Your order ORD-{YEAR}-000001 is placed."),
    ])
    at.chat_input[0].set_value("2 biryani for pickup, Ali Khan 03001234567").run()
    text = " ".join(m.value for m in at.markdown)
    assert "Please check your order" in text and "2 × Chicken Biryani" in text and "Total: PKR 840" in text
    assert len(at.get("image")) >= 1
    at.chat_input[0].set_value("yes").run()
    text = " ".join(m.value for m in at.markdown)
    assert f"Order ORD-{YEAR}-000001" in text and "Waiting for the restaurant to accept" in text and not at.exception
    svc.change_status(db, f"ORD-{YEAR}-000001", svc.CONFIRMED, phone_confirmed=True)                         # the receipt shows the live status
    at.run()
    assert "Accepted, being prepared" in " ".join(m.value for m in at.markdown)


def test_owner_is_told_when_there_are_no_pictures(monkeypatch, db):
    from chatbot.imagestore import ImageStore
    assert ImageStore(db).count() == 0
    at = page(monkeypatch, db, [call(("show_menu", {})), say("Here is our menu.")])
    at.chat_input[0].set_value("menu").run()
    assert any("No dish pictures in the database yet" in w.value for w in at.warning) and not at.exception


def test_a_stale_picture_helper_never_hides_the_menu(monkeypatch, db):
    """After `git pull` with the app still running, an older picture helper (without count()) can still be in memory."""
    at = page(monkeypatch, db, [call(("set_branch", {"branch": "PECHS"}), ("show_menu", {})), say("Here is our menu.")])

    class OldStore:
        def __init__(self, store):
            self.store = store

        def get(self, menu_id):
            return self.store.get(menu_id)

    at.session_state["images"] = OldStore(at.session_state["images"])
    at.chat_input[0].set_value("menu").run()
    assert at.get("button_group") and any("Chicken Biryani" in m.value for m in at.markdown) and not at.exception


def test_a_broken_card_is_explained_to_the_owner(monkeypatch, db):
    at = page(monkeypatch, db, [])
    at.session_state["messages"] = [{"role": "assistant", "content": "Here is our menu.", "tools": [],
                                     "card": {"kind": "menu", "category": None}}]
    monkeypatch.setattr(cards, "menu_sections", lambda *a, **k: 1 / 0)               # drawing the card fails
    at.run()
    assert any("menu card could not be drawn" in w.value and "git pull" in w.value for w in at.warning)
    assert any("Here is our menu." in m.value for m in at.markdown) and not at.exception   # the answer is still shown
