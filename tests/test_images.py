"""Persona, dish pictures (generation, import, placeholders, storage) and the picture cards in the chat page."""
import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

from app import config, images
from app.images import ImageError, ImageGenerator, ImageWriter
from chatbot import factory, gallery, persona
from chatbot.agent import ChatAgent
from chatbot.imagestore import ImageStore
from chatbot.sessions import SessionStore
from chatbot.tools import ToolBox
from tests.test_chatbot_agent import ScriptedLLM, call, say

APP = str(Path(__file__).resolve().parents[1] / "streamlit_app.py")


def png(color=(200, 50, 50), size=(900, 300)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


class FakeGenerator:
    model = "fake-image-model"

    def __init__(self, fail=(), fatal_on=None):
        self.calls, self.fail, self.fatal_on = [], set(fail), fatal_on

    def generate(self, prompt):
        self.calls.append(prompt)
        n = len(self.calls)
        if n == self.fatal_on:
            raise ImageError("billing needed")
        if n in self.fail:
            raise RuntimeError("blocked")
        return png()


# ------------------------------------------------------------------ pictures
def test_to_webp_crops_to_the_standard_size_and_shrinks():
    out = images.to_webp(png(size=(1600, 400)))
    im = Image.open(io.BytesIO(out))
    assert im.format == "WEBP" and im.size == (images.WIDTH, images.HEIGHT) and len(out) < 40_000


def test_to_webp_rejects_garbage():
    with pytest.raises(Exception):
        images.to_webp(b"not an image")


def test_placeholder_is_a_valid_picture_and_stable_per_category():
    a, b = images.placeholder_image("Chicken Biryani", "Pakistani"), images.placeholder_image("Chicken Karahi", "Pakistani")
    assert Image.open(io.BytesIO(a)).size == (images.WIDTH, images.HEIGHT)
    assert Image.open(io.BytesIO(a)).getpixel((5, 5)) == Image.open(io.BytesIO(b)).getpixel((5, 5))      # same category colour


def test_prompt_uses_only_the_dishs_own_data_and_forbids_text(db):
    item = db.menu_items.find_one({"_id": "MENU001"})
    prompt = images.build_prompt(item)
    assert "Chicken Biryani" in prompt and "Traditional Pakistani-style preparation" in prompt
    assert "Chicken bone-in" in prompt and "No text" in prompt and "people" in prompt
    assert prompt.count("Visible or key ingredients") == 1


def test_every_dish_gets_a_usable_prompt(db):
    for item in db.menu_items.find({}):
        p = images.build_prompt(item)
        assert item["item_name"] in p and len(p) < 1200


def test_vegetarian_prompt_forbids_meat(db):
    veg = next(i for i in db.menu_items.find({}) if (i.get("dietary_hint") or "").lower().startswith("veg"))
    assert "no meat" in images.build_prompt(veg)


# ------------------------------------------------------------------ storage
def test_writer_stores_one_document_per_dish_and_replaces_it(db):
    w = ImageWriter(db)
    w.put("MENU001", images.to_webp(png()), "ai", model="m", prompt="p")
    w.put("MENU001", images.to_webp(png((1, 2, 3))), "upload")
    assert db[config.IMAGE_COLLECTION].count_documents({}) == 1
    doc = w.get("MENU001")
    assert doc["source"] == "upload" and doc["mime"] == "image/webp" and doc["size_bytes"] == len(bytes(doc["data"]))


def test_writer_rejects_unknown_source(db):
    with pytest.raises(ValueError):
        ImageWriter(db).put("MENU001", b"x", "magic")


def test_store_reads_back_bytes_and_survives_errors(db, monkeypatch):
    ImageWriter(db).put("MENU001", images.to_webp(png()), "ai")
    store = ImageStore(db)
    data = store.get("MENU001")
    assert Image.open(io.BytesIO(data)).format == "WEBP" and store.get("MENU999") is None
    assert store.available_ids() == {"MENU001"}

    store2 = ImageStore(db)
    monkeypatch.setattr(store2.col, "find_one", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("down")))
    assert store2.get("MENU001") is None


def test_store_cache_is_bounded(db):
    w = ImageWriter(db)
    for m in ("MENU001", "MENU002", "MENU003"):
        w.put(m, images.to_webp(png()), "ai")
    store = ImageStore(db, cache_size=2)
    for m in ("MENU001", "MENU002", "MENU003"):
        store.get(m)
    assert len(store._cache) == 2


# ------------------------------------------------------------------ generation run
def test_generate_makes_pictures_skips_existing_and_reports(db):
    ImageWriter(db).put("MENU001", images.to_webp(png()), "upload")
    gen = FakeGenerator()
    stats = images.generate_all(db, gen, limit=3, sleep=0, out=lambda *_: None)
    assert stats["made"] == 3 and len(gen.calls) == 3
    assert ImageWriter(db).get("MENU001")["source"] == "upload"            # the owner's own photo is never overwritten
    again = images.generate_all(db, FakeGenerator(), ids={"MENU001", "MENU002"}, sleep=0, out=lambda *_: None)
    assert again["planned"] == 0


def test_generate_replaces_placeholders_and_force_redoes_ai(db):
    images.make_placeholders(db, out=lambda *_: None)
    assert images.generate_all(db, FakeGenerator(), ids={"MENU001"}, sleep=0, out=lambda *_: None)["made"] == 1
    assert ImageWriter(db).get("MENU001")["source"] == "ai"
    assert images.generate_all(db, FakeGenerator(), ids={"MENU001"}, sleep=0, out=lambda *_: None)["planned"] == 0
    assert images.generate_all(db, FakeGenerator(), ids={"MENU001"}, force=True, sleep=0, out=lambda *_: None)["made"] == 1


def test_one_blocked_dish_is_skipped_but_the_run_continues(db):
    stats = images.generate_all(db, FakeGenerator(fail={2}), limit=4, sleep=0, out=lambda *_: None)
    assert stats["made"] == 3 and stats["failed"] == 1 and stats["stopped"] is None


def test_billing_or_key_problem_stops_the_run_at_once(db):
    gen = FakeGenerator(fatal_on=2)
    stats = images.generate_all(db, gen, limit=10, sleep=0, out=lambda *_: None)
    assert stats["made"] == 1 and stats["stopped"] == "billing needed" and len(gen.calls) == 2


# ------------------------------------------------------------------ Gemini adapter (no network)
class FakeAPIError(Exception):
    def __init__(self, code, message=""):
        super().__init__(message or f"error {code}")
        self.code = code


def fake_client(*outcomes):
    seen = []

    def generate_content(model, contents, config):
        seen.append(config)
        out = outcomes[min(len(seen) - 1, len(outcomes) - 1)]
        if isinstance(out, Exception):
            raise out
        return out
    return SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)), seen


def image_response(data=b"IMG"):
    part = SimpleNamespace(inline_data=SimpleNamespace(data=data))
    return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[SimpleNamespace(inline_data=None), part]))])


def test_adapter_returns_the_image_bytes():
    client, _ = fake_client(image_response(b"PIXELS"))
    assert ImageGenerator(client=client).generate("a dish") == b"PIXELS"


def test_adapter_falls_back_to_a_simpler_request_when_a_setting_is_rejected():
    client, seen = fake_client(FakeAPIError(400), image_response(b"OK"))
    assert ImageGenerator(client=client).generate("a dish") == b"OK" and len(seen) == 2


@pytest.mark.parametrize("code,message,fragment", [
    (403, "denied", "key was refused"), (401, "bad", "key was refused"), (404, "gone", "was not found"),
    (429, "free tier quota exceeded, limit: 0", "billed")])
def test_adapter_fatal_errors_are_clear_and_not_retried(code, message, fragment):
    client, seen = fake_client(FakeAPIError(code, message))
    with pytest.raises(ImageError, match=fragment):
        ImageGenerator(client=client).generate("a dish")
    assert len(seen) == 1


def test_adapter_retries_a_busy_server_once_then_succeeds(monkeypatch):
    monkeypatch.setattr(images.time, "sleep", lambda *_: None)
    client, seen = fake_client(FakeAPIError(503), image_response(b"OK"))
    assert ImageGenerator(client=client).generate("a dish") == b"OK" and len(seen) == 2


def test_adapter_reports_a_blocked_response_as_a_single_dish_problem():
    client, _ = fake_client(SimpleNamespace(candidates=[]))
    with pytest.raises(RuntimeError, match="no image"):
        ImageGenerator(client=client).generate("a dish")


def test_adapter_without_a_key_fails_clearly(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    with pytest.raises(ImageError, match="GEMINI_API_KEY"):
        ImageGenerator()


# ------------------------------------------------------------------ own photos, placeholders, status, preview
def test_import_matches_by_id_or_name_and_reports_the_rest(db, tmp_path):
    (tmp_path / "MENU001.png").write_bytes(png())
    (tmp_path / "chicken-karahi.jpg").write_bytes(png())
    (tmp_path / "mystery dish.png").write_bytes(png())
    (tmp_path / "broken.png").write_bytes(b"nope")
    (tmp_path / "notes.txt").write_text("ignore me")
    karahi = db.menu_items.find_one({"item_name": "Chicken Karahi"})
    stats = images.import_folder(db, tmp_path, out=lambda *_: None)
    assert stats["imported"] == (2 if karahi else 1)
    assert "mystery dish.png" in stats["unmatched"] and "notes.txt" not in stats["unmatched"]
    assert ImageWriter(db).get("MENU001")["source"] == "upload"


def test_placeholders_fill_only_the_gaps(db):
    ImageWriter(db).put("MENU001", images.to_webp(png()), "ai")
    n = images.make_placeholders(db, out=lambda *_: None)
    assert n == db.menu_items.count_documents({}) - 1 and ImageWriter(db).get("MENU001")["source"] == "ai"
    assert images.make_placeholders(db, out=lambda *_: None) == 0


def test_status_counts_missing_and_orphans(db):
    ImageWriter(db).put("MENU001", images.to_webp(png()), "ai")
    ImageWriter(db).put("GONE", images.to_webp(png()), "upload")
    s = images.status(db)
    assert s["with_picture"] == 1 and s["by_source"]["ai"] == 1 and s["orphans"] == ["GONE"]
    assert len(s["missing"]) == s["dishes"] - 1


def test_preview_page_embeds_pictures_and_marks_missing_dishes(db):
    ImageWriter(db).put("MENU001", images.to_webp(png()), "ai")
    page = images.preview_html(db)
    assert "data:image/webp;base64," in page and "no picture" in page and "Chicken Biryani" in page


# ------------------------------------------------------------------ command line cost gate
def test_generate_command_does_nothing_without_yes(db, monkeypatch, capsys):
    monkeypatch.setattr("app.db.get_db", lambda: db)
    monkeypatch.setattr(images, "ImageGenerator", lambda: pytest.fail("must not create a generator without --yes"))
    assert images.main(["generate", "--limit", "3"]) == 0
    out = capsys.readouterr().out
    assert "Estimated cost" in out and "Nothing was generated" in out and db[config.IMAGE_COLLECTION].count_documents({}) == 0


def test_generate_command_with_yes_runs_and_reports(db, monkeypatch, capsys):
    monkeypatch.setattr("app.db.get_db", lambda: db)
    monkeypatch.setattr(images, "ImageGenerator", lambda: FakeGenerator())
    monkeypatch.setattr(config, "IMAGE_SLEEP_SECONDS", 0)
    assert images.main(["generate", "--limit", "2", "--yes"]) == 0
    assert "2 made" in capsys.readouterr().out and db[config.IMAGE_COLLECTION].count_documents({}) == 2


def test_generate_command_exit_code_shows_an_early_stop(db, monkeypatch):
    monkeypatch.setattr("app.db.get_db", lambda: db)
    monkeypatch.setattr(images, "ImageGenerator", lambda: FakeGenerator(fatal_on=1))
    monkeypatch.setattr(config, "IMAGE_SLEEP_SECONDS", 0)
    assert images.main(["generate", "--limit", "2", "--yes"]) == 1


# ------------------------------------------------------------------ which pictures go under an answer
def log_of(**tools):
    return [{"tool": t, "args": {}, "result": r} for t, r in tools.items()]


SEARCH = {"search_menu": {"count": 2, "results": [{"menu_id": "MENU001", "name": "Chicken Biryani"},
                                                  {"menu_id": "MENU002", "name": "Beef Biryani"}]}}


def test_only_dishes_that_were_looked_up_and_named_in_the_answer_get_a_picture():
    picks = gallery.pick_dishes(log_of(**SEARCH), "The Chicken Biryani is PKR 420.")
    assert [p["menu_id"] for p in picks] == ["MENU001"]


def test_pictures_follow_the_order_of_mention_and_are_capped():
    log = log_of(search_menu={"results": [{"menu_id": f"M{i}", "name": f"Dish {c}"} for i, c in enumerate("ABCDE")]})
    picks = gallery.pick_dishes(log, "Dish C, then Dish A, Dish E and Dish B.", limit=3)
    assert [p["name"] for p in picks] == ["Dish C", "Dish A", "Dish E"]


def test_no_picture_when_nothing_was_looked_up_or_a_tool_failed():
    assert gallery.pick_dishes([], "Chicken Biryani is lovely.") == []
    assert gallery.pick_dishes(log_of(get_item_details={"error": "not found", "menu_id": "MENU001", "name": "Chicken Biryani"}),
                               "Chicken Biryani") == []
    assert gallery.pick_dishes(log_of(view_cart={"menu_id": "MENU001", "name": "Chicken Biryani"}), "Chicken Biryani") == []


def test_availability_and_cart_results_also_identify_the_dish(db):
    box = ToolBox(db)
    avail = box.call("check_availability", {"menu_id": "MENU001"})
    assert avail["menu_id"] == "MENU001"
    box.call("set_branch", {"branch": "PECHS"})
    added = box.call("add_to_cart", {"menu_id": "MENU001"})
    assert added["menu_id"] == "MENU001" and added["name"] == "Chicken Biryani"
    assert [p["menu_id"] for p in gallery.pick_dishes(log_of(add_to_cart=added), "Added one Chicken Biryani.")] == ["MENU001"]


def test_missing_pictures_are_filtered_out():
    assert gallery.pick_dishes(log_of(**SEARCH), "Chicken Biryani and Beef Biryani.", has_picture=lambda m: m == "MENU002") == \
        [{"menu_id": "MENU002", "name": "Beef Biryani"}]


# ------------------------------------------------------------------ persona
def test_system_prompt_carries_the_concierge_persona_and_configured_name(db, monkeypatch):
    monkeypatch.setattr(config, "ASSISTANT_NAME", "Test Concierge")
    prompt = ChatAgent(ScriptedLLM([]), ToolBox(db)).system_prompt()
    assert '"Test Concierge"' in prompt and "formal, precise and concise" in prompt and "No emojis" in prompt
    assert "{name}" not in prompt and "{persona}" not in prompt


def test_persona_never_outranks_the_grounding_rules(db):
    prompt = ChatAgent(ScriptedLLM([]), ToolBox(db)).system_prompt()
    assert prompt.index("GROUNDING RULES") < prompt.index("formal, precise and concise")
    assert "never override the grounding" in prompt


def test_greeting_is_formal_and_has_no_emoji():
    g = persona.greeting()
    assert persona.name() in g and "!" not in g and all(ord(c) < 0x2000 for c in g)


# ------------------------------------------------------------------ the chat page
def make_app(monkeypatch, db, script, **env):
    monkeypatch.setenv("MIN_SECONDS_BETWEEN_MESSAGES", "0")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    llm = ScriptedLLM(script)
    monkeypatch.setattr(factory, "build_agent", lambda: ChatAgent(llm, ToolBox(db)))
    monkeypatch.setattr(factory, "build_store", lambda: SessionStore(db))
    return AppTest.from_file(APP, default_timeout=30)


ASK = [call(("search_menu", {"query": "chicken biryani"})), say("The Chicken Biryani is PKR 420.")]


def test_answer_shows_the_dish_picture_and_caption(monkeypatch, db):
    ImageWriter(db).put("MENU001", images.to_webp(png()), "ai")
    at = make_app(monkeypatch, db, ASK).run()
    at.chat_input[0].set_value("price of chicken biryani").run()
    assert not at.exception
    shown = [e for e in at.main if e.type == "image"]
    assert len(shown) == 1 and "Chicken Biryani" in str(shown[0].proto)
    assert at.session_state.messages[-1]["pics"] == [{"menu_id": "MENU001", "name": "Chicken Biryani"}]


def test_answer_without_a_stored_picture_still_works(monkeypatch, db):
    at = make_app(monkeypatch, db, ASK).run()
    at.chat_input[0].set_value("price of chicken biryani").run()
    assert not at.exception and "PKR 420" in at.chat_message[-1].markdown[0].value
    assert not [e for e in at.main if e.type == "image"] and at.session_state.messages[-1]["pics"] == []


def test_pictures_can_be_switched_off(monkeypatch, db):
    ImageWriter(db).put("MENU001", images.to_webp(png()), "ai")
    at = make_app(monkeypatch, db, ASK, SHOW_IMAGES="false")
    at.run()
    at.chat_input[0].set_value("price").run()
    assert not at.exception and not at.session_state.messages[-1]["pics"]


def test_page_uses_the_persona_greeting_and_examples(monkeypatch, db):
    at = make_app(monkeypatch, db, []).run()
    assert not at.exception and persona.greeting() in at.chat_message[0].markdown[0].value
    assert [b.label for b in at.sidebar.button if b.label in persona.EXAMPLES] == persona.EXAMPLES
