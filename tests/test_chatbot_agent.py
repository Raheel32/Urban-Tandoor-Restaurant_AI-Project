"""Agent loop, Gemini adapter (against the real SDK types, no network) and the Streamlit app."""
from pathlib import Path

import pytest
from google.genai import types

from chatbot import factory
from chatbot.agent import ChatAgent, FALLBACK_TEXT
from chatbot.sessions import SessionStore
from chatbot.llm import GeminiLLM, LLMError, LLMResult, ToolCall, _to_gemini_schema
from chatbot.tools import TOOL_SPECS, ToolBox


class ScriptedLLM:
    """Stands in for the model: plays back a script and records everything it was shown."""

    def __init__(self, script):
        self.script, self.seen = list(script), []

    def user_message(self, text):
        return {"role": "user", "text": text}

    def model_message(self, text):
        return {"role": "model", "text": text}

    def tool_results_message(self, results):
        return {"role": "tool", "results": [(c.name, o) for c, o in results]}

    def generate(self, system, history, specs):
        self.seen.append({"system": system, "history": list(history), "specs": specs})
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def say(text):
    return LLMResult(text=text, calls=[], content={"role": "model", "text": text})


def call(*calls):
    return LLMResult(text="", calls=[ToolCall(n, a, f"id{i}") for i, (n, a) in enumerate(calls)],
                     content={"role": "model", "calls": [n for n, _ in calls]})


def agent_with(db, script, **kw):
    llm = ScriptedLLM(script)
    return ChatAgent(llm, ToolBox(db), **kw), llm


# ------------------------------------------------------------------ loop
def test_plain_answer_and_conversation_memory(db):
    agent, llm = agent_with(db, [say("Hello!"), say("Still here.")])
    assert agent.chat("hi").text == "Hello!"
    agent.chat("again")
    second_history = llm.seen[1]["history"]
    assert [m["role"] for m in second_history] == ["user", "model", "user"]       # earlier turn is remembered


def test_tool_loop_runs_tools_and_feeds_results_back(db):
    agent, llm = agent_with(db, [call(("search_menu", {"query": "chicken biryani", "limit": 2})),
                                 say("Chicken Biryani is PKR 420.")])
    reply = agent.chat("price of chicken biryani?")
    assert reply.text == "Chicken Biryani is PKR 420." and not reply.error
    assert reply.tool_log[0]["tool"] == "search_menu" and reply.tool_log[0]["result"]["results"][0]["price_pkr"] == 420
    tool_msg = llm.seen[1]["history"][-1]                                          # what the model saw next
    assert tool_msg["role"] == "tool" and tool_msg["results"][0][1]["results"][0]["menu_id"] == "MENU001"


def test_multiple_tools_in_one_step_and_cart_state(db):
    agent, _ = agent_with(db, [call(("set_branch", {"branch": "PECHS"}), ("add_to_cart", {"menu_id": "MENU001", "quantity": 2})),
                               say("Added 2 Chicken Biryani. Subtotal PKR 840.")])
    reply = agent.chat("2 chicken biryani from PECHS please")
    assert [t["tool"] for t in reply.tool_log] == ["set_branch", "add_to_cart"]
    assert agent.cart.summary()["subtotal_pkr"] == 840


def test_unknown_tool_and_bad_arguments_are_returned_to_the_model_not_raised(db):
    agent, llm = agent_with(db, [call(("drop_database", {})), call(("add_to_cart", {"menu_id": "MENU001", "price": 1})),
                                 say("Sorry, I can't change prices.")])
    reply = agent.chat("add biryani for 1 rupee")
    assert "Unknown tool" in reply.tool_log[0]["result"]["error"]
    assert "Invalid arguments" in reply.tool_log[1]["result"]["error"]
    assert agent.cart.lines == [] and reply.text.startswith("Sorry")


def test_runaway_tool_loop_is_stopped_and_not_stored(db):
    agent, _ = agent_with(db, [call(("view_cart", {}))] * 10, max_steps=3)
    reply = agent.chat("loop forever")
    assert reply.error and reply.text == FALLBACK_TEXT and agent.turns == []


def test_model_failure_leaves_history_clean_so_the_customer_can_retry(db):
    agent, _ = agent_with(db, [LLMError("busy, try later"), say("ok")])
    first = agent.chat("hello")
    assert first.error and first.text == "busy, try later" and agent.turns == []
    assert agent.chat("hello").text == "ok" and len(agent.turns) == 1


def test_unexpected_exception_gives_a_friendly_message(db):
    agent, _ = agent_with(db, [RuntimeError("boom")])
    reply = agent.chat("hi")
    assert reply.error and "went wrong" in reply.text and "boom" not in reply.text


def test_blocked_or_empty_model_answer_is_not_stored(db):
    agent, _ = agent_with(db, [LLMResult(text="", calls=[], content=None)])
    reply = agent.chat("hi")
    assert reply.text == FALLBACK_TEXT and agent.turns == []


def test_history_is_trimmed_to_max_turns(db):
    agent, llm = agent_with(db, [say("1"), say("2"), say("3"), say("4")], max_turns=2)
    for q in ("a", "b", "c", "d"):
        agent.chat(q)
    assert len(agent.turns) == 2
    users = lambda i: [m["text"] for m in llm.seen[i]["history"] if m["role"] == "user"]
    assert users(2) == ["a", "b", "c"]          # before the 3rd answer nothing had been trimmed yet
    assert users(3) == ["b", "c", "d"]          # 'a' has dropped out of the context window


def test_input_is_trimmed_and_empty_input_rejected(db):
    agent, llm = agent_with(db, [say("ok")])
    assert agent.chat("   ").error
    agent.chat("x" * 5000)
    assert len(llm.seen[0]["history"][0]["text"]) == 600


def test_system_prompt_contains_time_branches_categories_and_rules(db):
    agent, _ = agent_with(db, [])
    prompt = agent.system_prompt()
    for needle in ("PECHS", "Gulshan-e-Iqbal", "BBQ", "Pakistan time", "UNVERIFIED", "subtotal", "PREVIEW", "DEALS are drafts"):
        assert needle in prompt, needle


def test_reset_clears_conversation_and_cart(db):
    agent, _ = agent_with(db, [call(("set_branch", {"branch": "PECHS"}), ("add_to_cart", {"menu_id": "MENU001"})), say("done")])
    agent.chat("order")
    agent.reset()
    assert agent.turns == [] and agent.cart.lines == [] and agent.cart.branch_id is None


# ------------------------------------------------------------------ Gemini adapter (real SDK types, fake client)
class FakeGenAIClient:
    def __init__(self, behaviours):
        self.behaviours, self.configs = list(behaviours), []
        self.models = self

    def generate_content(self, model, contents, config):
        self.configs.append((model, contents, config))
        b = self.behaviours.pop(0)
        if isinstance(b, Exception):
            raise b
        return b


class FakeAPIError(Exception):
    def __init__(self, code):
        super().__init__(f"error {code}")
        self.code = code


def response(*parts):
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=list(parts)))])


def test_every_tool_spec_converts_to_a_valid_gemini_declaration():
    llm = GeminiLLM(client=FakeGenAIClient([]))
    decls = llm._declarations(TOOL_SPECS)
    assert [d.name for d in decls] == [s["name"] for s in TOOL_SPECS]
    add = next(d for d in decls if d.name == "add_to_cart")
    assert add.parameters.properties["addon_ids"].type == types.Type.ARRAY and add.parameters.required == ["menu_id"]
    assert next(d for d in decls if d.name == "view_cart").parameters is None
    assert _to_gemini_schema({"type": "object", "properties": {"q": {"type": "string"}}}) == \
        {"type": "OBJECT", "properties": {"q": {"type": "STRING"}}}


def test_gemini_messages_carry_function_call_ids():
    llm = GeminiLLM(client=FakeGenAIClient([]))
    user = llm.user_message("hello")
    assert user.role == "user" and user.parts[0].text == "hello"
    msg = llm.tool_results_message([(ToolCall("search_menu", {}, "abc123"), {"count": 1})])
    fr = msg.parts[0].function_response
    assert fr.id == "abc123" and fr.name == "search_menu" and fr.response == {"result": {"count": 1}}


def test_gemini_parse_text_and_function_calls():
    client = FakeGenAIClient([response(
        types.Part(function_call=types.FunctionCall(id="c1", name="search_menu", args={"query": "biryani", "limit": 3})),
        types.Part(function_call=types.FunctionCall(id="c2", name="view_cart", args={}))),
        response(types.Part.from_text(text="  PKR 420  "))])
    llm = GeminiLLM(client=client)
    r1 = llm.generate("sys", [llm.user_message("hi")], TOOL_SPECS)
    assert [(c.name, c.id) for c in r1.calls] == [("search_menu", "c1"), ("view_cart", "c2")]
    assert r1.calls[0].args == {"query": "biryani", "limit": 3} and r1.content.role == "model"
    r2 = llm.generate("sys", [llm.user_message("hi")], TOOL_SPECS)
    assert r2.text == "PKR 420" and not r2.calls
    model, contents, cfg = client.configs[0]
    assert model == "gemini-3.5-flash-lite" and cfg.system_instruction == "sys"
    assert cfg.automatic_function_calling.disable is True and len(cfg.tools[0].function_declarations) == len(TOOL_SPECS)


def test_gemini_empty_candidates_are_reported_as_unusable():
    llm = GeminiLLM(client=FakeGenAIClient([types.GenerateContentResponse(candidates=[]), types.GenerateContentResponse()]))
    assert llm.generate("s", [], TOOL_SPECS).content is None
    assert llm.generate("s", [], TOOL_SPECS).content is None


def test_gemini_retries_rate_limits_then_gives_a_friendly_error(monkeypatch):
    monkeypatch.setattr("chatbot.llm.time.sleep", lambda s: None)
    client = FakeGenAIClient([FakeAPIError(429)] * 4)
    with pytest.raises(LLMError, match="very busy"):
        GeminiLLM(client=client).generate("s", [], TOOL_SPECS)
    assert len(client.configs) == 2                                   # one quick retry, then a clear message
    ok = FakeGenAIClient([FakeAPIError(503), response(types.Part.from_text(text="hi"))])
    assert GeminiLLM(client=ok).generate("s", [], TOOL_SPECS).text == "hi"


@pytest.mark.parametrize("code, fragment", [(401, "API key"), (404, "GEMINI_CHAT_MODEL"),
                                            (503, "overloaded or too slow"), (504, "gemini-3.5-flash-lite")])
def test_gemini_errors_become_actionable_messages(monkeypatch, code, fragment):
    monkeypatch.setattr("chatbot.llm.time.sleep", lambda s: None)
    with pytest.raises(LLMError, match=fragment):
        GeminiLLM(client=FakeGenAIClient([FakeAPIError(code)] * 4)).generate("s", [], TOOL_SPECS)


def test_timeouts_without_a_status_code_get_the_same_helpful_message():
    class FakeTimeout(Exception):
        pass
    with pytest.raises(LLMError, match="overloaded or too slow"):
        GeminiLLM(client=FakeGenAIClient([FakeTimeout("The read operation timed out")])).generate("s", [], TOOL_SPECS)


def test_a_503_is_retried_once_then_succeeds(monkeypatch):
    monkeypatch.setattr("chatbot.llm.time.sleep", lambda s: None)
    client = FakeGenAIClient([FakeAPIError(503), response(types.Part.from_text(text="fine"))])
    assert GeminiLLM(client=client).generate("s", [], TOOL_SPECS).text == "fine" and len(client.configs) == 2


def test_missing_api_key_is_a_clear_error(monkeypatch):
    monkeypatch.setattr("chatbot.llm.config.GEMINI_API_KEY", "")
    with pytest.raises(LLMError, match="GEMINI_API_KEY"):
        GeminiLLM()


# ------------------------------------------------------------------ Streamlit app (headless)
def test_streamlit_app_end_to_end(monkeypatch, db):
    from streamlit.testing.v1 import AppTest
    llm = ScriptedLLM([
        call(("set_branch", {"branch": "PECHS"}), ("add_to_cart", {"menu_id": "MENU001", "quantity": 2})),
        say("Added 2 Chicken Biryani to your cart. Subtotal: PKR 840.")])
    monkeypatch.setattr(factory, "build_agent", lambda: ChatAgent(llm, ToolBox(db)))
    monkeypatch.setattr(factory, "build_store", lambda: SessionStore(db))
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "streamlit_app.py"), default_timeout=30).run()
    assert not at.exception and "Urban Tandoor assistant" in at.chat_message[0].markdown[0].value
    assert at.sidebar.selectbox[0].value == "(not chosen)"

    at.chat_input[0].set_value("2 chicken biryani from PECHS").run()
    assert not at.exception
    texts = [m.markdown[0].value for m in at.chat_message]
    assert texts[-2] == "2 chicken biryani from PECHS" and "Subtotal: PKR 840" in texts[-1]
    assert at.sidebar.selectbox[0].value == "PECHS"                              # sidebar followed the bot's tool call
    assert any("PKR 840" in m.value for m in at.sidebar.markdown) or at.sidebar.metric[0].value == "PKR 840"
    assert at.sidebar.metric[0].value == "PKR 840"


# ------------------------------------------------------------------ speed protections
def test_agent_reports_where_time_goes(db):
    agent, _ = agent_with(db, [call(("view_cart", {})), say("empty")])
    reply = agent.chat("what is in my cart?")
    assert set(reply.seconds) == {"total", "model", "tools"} and reply.seconds["total"] >= reply.seconds["tools"]
    assert "seconds" in reply.tool_log[0]


def test_thinking_effort_is_lowered_for_gemini_3_only(monkeypatch):
    client = FakeGenAIClient([response(types.Part.from_text(text="a")), response(types.Part.from_text(text="b")),
                              response(types.Part.from_text(text="c"))])
    GeminiLLM(client=client, model="gemini-3.5-flash").generate("s", [], TOOL_SPECS)
    assert client.configs[0][2].thinking_config.thinking_level == types.ThinkingLevel.LOW
    GeminiLLM(client=client, model="gemini-2.5-flash").generate("s", [], TOOL_SPECS)
    assert client.configs[1][2].thinking_config is None
    monkeypatch.setattr("chatbot.llm.config.GEMINI_THINKING_LEVEL", "")
    GeminiLLM(client=client, model="gemini-3.5-flash").generate("s", [], TOOL_SPECS)
    assert client.configs[2][2].thinking_config is None


class FakeEmbedClient:
    def __init__(self, behaviours):
        self.behaviours, self.calls = list(behaviours), 0
        self.models = self

    def embed_content(self, model, contents, config):
        self.calls += 1
        b = self.behaviours.pop(0)
        if isinstance(b, Exception):
            raise b
        return types.EmbedContentResponse(embeddings=[types.ContentEmbedding(values=[3.0, 4.0]) for _ in contents])


def test_embedding_permanent_errors_fail_immediately_without_sleeping(monkeypatch):
    from app.embeddings import EmbeddingError, GeminiEmbedder
    slept = []
    monkeypatch.setattr("app.embeddings.time.sleep", lambda s: slept.append(s))
    client = FakeEmbedClient([FakeAPIError(404)] * 6)
    with pytest.raises(EmbeddingError, match="GEMINI_EMBED_MODEL"):
        GeminiEmbedder(client=client).embed_query("x")
    assert client.calls == 1 and slept == []                       # was: 6 tries and ~2 minutes of waiting


def test_query_embedding_gives_up_quickly_on_rate_limits_but_ingest_stays_patient(monkeypatch):
    from app.embeddings import EmbeddingError, GeminiEmbedder
    slept = []
    monkeypatch.setattr("app.embeddings.time.sleep", lambda s: slept.append(s))
    q = FakeEmbedClient([FakeAPIError(429)] * 6)
    with pytest.raises(EmbeddingError):
        GeminiEmbedder(client=q).embed_query("x")
    assert q.calls == 2 and sum(slept) <= 1                        # a customer never waits more than ~1 s of back-off
    slept.clear()
    d = FakeEmbedClient([FakeAPIError(429)] * 6)
    with pytest.raises(EmbeddingError):
        GeminiEmbedder(client=d).embed_documents(["x"])
    assert d.calls == 6                                            # ingest keeps trying
    ok = FakeEmbedClient([FakeAPIError(503), "fine"])             # one hiccup, then success
    vec = GeminiEmbedder(client=ok).embed_query("x")
    assert ok.calls == 2 and len(vec) == 2 and isinstance(vec[0], float)       # ONE vector, not a list of vectors
    assert abs(sum(v * v for v in vec) - 1) < 1e-9


def test_sdk_hidden_retries_are_disabled_and_timeouts_set(monkeypatch):
    seen = {}

    class CapturingClient:
        def __init__(self, api_key, http_options):
            seen["opts"] = http_options
            self.models = self

    monkeypatch.setattr("google.genai.Client", CapturingClient)
    monkeypatch.setattr("chatbot.llm.config.GEMINI_API_KEY", "real-looking-key")
    GeminiLLM()
    assert seen["opts"].retry_options.attempts == 1 and seen["opts"].timeout == 20_000
    monkeypatch.setattr("app.embeddings.config.GEMINI_API_KEY", "real-looking-key")
    from app.embeddings import GeminiEmbedder
    GeminiEmbedder()
    assert seen["opts"].retry_options.attempts == 1 and seen["opts"].timeout == 20_000


# ------------------------------------------------------------------ deployment protections (Streamlit app)
def _app(monkeypatch, db, llm, **env):
    from streamlit.testing.v1 import AppTest
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(factory, "build_agent", lambda: ChatAgent(llm, ToolBox(db)))
    monkeypatch.setattr(factory, "build_store", lambda: SessionStore(db))
    return AppTest.from_file(str(Path(__file__).resolve().parents[1] / "streamlit_app.py"), default_timeout=30)


def test_access_code_gate_blocks_everything_until_the_code_is_entered(monkeypatch, db):
    llm = ScriptedLLM([say("hello")])
    built = []
    monkeypatch.setattr(factory, "build_agent", lambda: built.append(1) or ChatAgent(llm, ToolBox(db)))
    monkeypatch.setattr(factory, "build_store", lambda: SessionStore(db))
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("APP_ACCESS_CODE", "sesame")
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "streamlit_app.py"), default_timeout=30).run()
    assert not at.exception and len(at.chat_input) == 0 and built == []          # no chat, no agent, no database access
    at.text_input[0].set_value("wrong").run()
    assert at.error and len(at.chat_input) == 0
    at.text_input[0].set_value("sesame").run()
    assert not at.exception and len(at.chat_input) == 1 and built == [1]


def test_no_gate_when_no_access_code_is_set(monkeypatch, db):
    monkeypatch.delenv("APP_ACCESS_CODE", raising=False)
    at = _app(monkeypatch, db, ScriptedLLM([])).run()
    assert len(at.chat_input) == 1 and not any(t.label == "Access code" for t in at.text_input)


def test_session_message_cap_stops_calls_to_the_model(monkeypatch, db):
    llm = ScriptedLLM([say("one"), say("two"), say("three")])
    at = _app(monkeypatch, db, llm, MAX_USER_MESSAGES_PER_SESSION="2", MIN_SECONDS_BETWEEN_MESSAGES="0").run()
    for text in ("a", "b", "c"):
        at.chat_input[0].set_value(text).run()
    assert len(llm.seen) == 2                                        # the third message never reached the model
    assert any("message limit" in w.value for w in at.warning)


def test_messages_sent_too_fast_are_ignored(monkeypatch, db):
    llm = ScriptedLLM([say("one"), say("two")])
    at = _app(monkeypatch, db, llm, MIN_SECONDS_BETWEEN_MESSAGES="60").run()
    at.chat_input[0].set_value("first").run()
    at.chat_input[0].set_value("second").run()
    assert len(llm.seen) == 1 and any("wait a moment" in w.value for w in at.warning)


def test_lookup_panel_can_be_hidden_for_customers(monkeypatch, db):
    steps = [call(("view_cart", {})), say("Your cart is empty.")]
    shown = _app(monkeypatch, db, ScriptedLLM(list(steps)), SHOW_LOOKUPS="true").run()
    shown.chat_input[0].set_value("cart?").run()
    assert len(shown.expander) == 1
    hidden = _app(monkeypatch, db, ScriptedLLM(list(steps)), SHOW_LOOKUPS="false").run()
    hidden.chat_input[0].set_value("cart?").run()
    assert len(hidden.expander) == 0 and any("empty" in m.markdown[0].value for m in hidden.chat_message)


def test_streamlit_secrets_are_copied_into_the_environment(monkeypatch, db):
    monkeypatch.delenv("APP_ACCESS_CODE", raising=False)
    at = _app(monkeypatch, db, ScriptedLLM([]))
    at.secrets["APP_ACCESS_CODE"] = "from-secrets"
    at.run()
    assert len(at.text_input) == 1 and len(at.chat_input) == 0           # the gate appeared: the secret was honoured
    import os
    monkeypatch.setenv("APP_ACCESS_CODE", "from-environment")            # a real env var takes priority over a secret
    at2 = _app(monkeypatch, db, ScriptedLLM([]))
    at2.secrets["APP_ACCESS_CODE"] = "from-secrets"
    at2.run()
    at2.text_input[0].set_value("from-environment").run()
    assert len(at2.chat_input) == 1
