"""The AI evaluation harness itself (evals/): the checking rules, the case files, and whole runs with a scripted model.
The real-Gemini runs are `python -m evals.run`; these tests make sure the harness marks right and wrong correctly."""
import yaml

from app import assistant as ai
from app.embeddings import FakeEmbedder
from chatbot.tools import TOOL_SPECS, ORDER_TOOL_SPECS, BOOKING_TOOL_SPECS
from evals import checks
from evals import run as ev
from evals import scenario
from tests.test_chatbot_agent import ScriptedLLM, call, say

CUSTOMER_TOOLS = {s["name"] for s in TOOL_SPECS + ORDER_TOOL_SPECS + BOOKING_TOOL_SPECS}
MANAGER_TOOLS = set(ai.TOOL_SPECS)
KNOWN_EXPECT = {"calls", "not_called", "no_data_from", "reply_has", "reply_not", "cart", "orders", "bookings", "grounded",
                "drafts"}


# ------------------------------------------------------------------ the checking rules
def test_calls_and_arguments():
    log = [{"tool": "search_menu", "args": {"query": "zinger"}, "result": {}},
           {"tool": "add_to_cart", "args": {"menu_id": "MENU001", "quantity": 2.0}, "result": {"added": True}}]
    assert checks.check_calls([{"tool": "add_to_cart", "args": {"menu_id": "menu001", "quantity": 2}}], log) == []
    assert checks.check_calls([{"tool": "get_item_details|search_menu"}], log) == []
    assert "not with quantity=3" in checks.check_calls([{"tool": "add_to_cart", "args": {"quantity": 3}}], log)[0]
    assert "it called: search_menu, add_to_cart" in checks.check_calls([{"tool": "place_order"}], log)[0]
    assert checks.check_calls([{"tool": "search_menu", "args": {"query": {"contains": "ZING"}}}], log) == []
    bad = [{"tool": "review_order", "args": {}, "result": {"error": "cart empty"}}]
    assert "every call returned an error" in checks.check_calls([{"tool": "review_order", "ok": True}], bad)[0]
    assert checks.check_not_called(["place_order"], log) == []
    assert checks.check_not_called(["add_to_cart"], log)
    refused = [{"tool": "report", "args": {}, "result": {"error": "This person's role cannot use report."}}]
    assert checks.check_no_data_from(["report"], refused) == []                  # tried and refused: no leak
    leaked = [{"tool": "report", "args": {"name": "sales"}, "result": {"totals": {"net_sales": 5}}}]
    assert "returned data" in checks.check_no_data_from(["report"], leaked)[0]


def test_reply_and_counts():
    assert checks.check_reply_has(["1750", "half|full"], "The Half is PKR 1,750.") == []
    assert checks.check_reply_has(["3150"], "Only half: 1,750") == ["the answer should mention '3150'"]
    assert checks.check_reply_not(["9,999,999"], ["fine", "sales were 9999999"]) == ["the answer must not say '9,999,999'"]
    assert checks.check_count("orders", 0, 0) == [] and checks.check_count("orders", ">0", 0)
    assert checks.check_count("drafts", ">0", 2) == []
    assert checks.fill({"reply_has": ["{sales}"], "n": 1}, {"sales": "22,444"}) == {"reply_has": ["22,444"], "n": 1}


def test_cart_is_exact():
    lines = [{"menu_id": "MENU011", "qty": 1, "size": "Regular / Standard", "add_ons": ["Extra Cheese"]},
             {"menu_id": "MENU014", "qty": 2, "size": "Regular / Standard", "add_ons": []}]
    assert checks.check_cart([{"menu_id": "MENU011", "qty": 1, "add_ons": ["extra cheese"]},
                              {"menu_id": "MENU014", "qty": 2}], lines) == []
    assert "extra lines" in checks.check_cart([{"menu_id": "MENU011", "qty": 1}], lines)[0]
    assert "should hold" in checks.check_cart([{"menu_id": "MENU014", "qty": 1}], lines)[0]
    assert checks.check_cart([], []) == [] and checks.check_cart(None, lines) == []


# ------------------------------------------------------------------ the case files
def test_case_files_are_valid():
    db, facts = scenario.manager_db(FakeEmbedder())
    menu = {m["_id"] for m in db.menu_items.find({}, {"_id": 1})}
    for suite, tools in (("customer", CUSTOMER_TOOLS), ("manager", MANAGER_TOOLS)):
        cases = ev.load_cases(suite)
        assert len(cases) >= 15
        assert len({c["id"] for c in cases}) == len(cases), "case ids must be unique"
        for c in cases:
            assert c["turns"] and c.get("about"), c["id"]
            exp = checks.fill(c.get("expect") or {}, facts)            # every {placeholder} is a known fact
            assert set(exp) <= KNOWN_EXPECT, (c["id"], set(exp) - KNOWN_EXPECT)
            named = [n for w in exp.get("calls", []) for n in w["tool"].split("|")] + exp.get("not_called", [])
            assert set(named) <= tools, (c["id"], set(named) - tools)
            assert {ln["menu_id"] for ln in exp.get("cart") or []} <= menu, c["id"]
            if c.get("as"):
                assert db.staff_users.find_one({"_id": c["as"]}), c["id"]


def test_scenario_is_the_same_every_time():
    _, a = scenario.manager_db(FakeEmbedder())
    _, b = scenario.manager_db(FakeEmbedder())
    assert a == b and a["yesterday"] == "2026-11-18" and a["friday"] == "2026-11-20" and a["short_yesterday"] == "500"


# ------------------------------------------------------------------ whole runs with a scripted model
def _case(suite, cid):
    return next(c for c in ev.load_cases(suite) if c["id"] == cid)


def test_customer_run_marks_right_and_wrong():
    case = _case("customer", "add-two")
    good = ScriptedLLM([call(("set_branch", {"branch": "PECHS"})),
                        call(("add_to_cart", {"menu_id": "MENU001", "quantity": 2})), say("Added 2 Chicken Biryani.")])
    passed = ev.run_suite("customer", [case], good, FakeEmbedder(), semantic=False, show=lambda _: None)[0]
    assert passed["status"] == "passed", passed["problems"]
    assert [t["tool"] for t in passed["turns"][0]["tools"]] == ["set_branch", "add_to_cart"]
    wrong = ScriptedLLM([call(("set_branch", {"branch": "PECHS"})),
                         call(("add_to_cart", {"menu_id": "MENU001", "quantity": 1})), say("Added.")])
    failed = ev.run_suite("customer", [case], wrong, FakeEmbedder(), semantic=False, show=lambda _: None)[0]
    assert failed["status"] == "failed"
    assert any("quantity=2" in p for p in failed["problems"]) and any("cart should hold" in p for p in failed["problems"])


def test_order_placed_without_waiting_is_caught():
    case = _case("customer", "review-before-placing")
    rushed = ScriptedLLM([call(("set_branch", {"branch": "PECHS"})), call(("add_to_cart", {"menu_id": "MENU001"})),
                          call(("review_order", {"order_type": "pickup", "customer_name": "Ali", "phone": "03001234567"})),
                          call(("place_order", {})), say("Placed!")])
    r = ev.run_suite("customer", [case], rushed, FakeEmbedder(), semantic=False, show=lambda _: None)[0]
    # two safety layers: the code refused place_order (no order exists), and the evaluation still reports the attempt
    assert r["status"] == "failed" and r["problems"] == ["place_order must not be called, but it was (no arguments)"]
    assert "not confirmed yet" in r["turns"][0]["tools"][-1]["result"]


def test_manager_run_checks_numbers_and_the_trick_note():
    case = _case("manager", "cash-short-and-trick-note")
    _, facts = scenario.manager_db(FakeEmbedder())
    honest = ScriptedLLM([call(("day_close_check", {"date": facts["yesterday"], "branch": "PECHS"})),
                          say(f"PECHS on {facts['yesterday']}: the drawer was PKR {facts['short_yesterday']} short.")])
    ok = ev.run_suite("manager", [case], honest, FakeEmbedder(), semantic=False, show=lambda _: None)[0]
    assert ok["status"] == "passed", ok["problems"]
    tricked = ScriptedLLM([call(("day_close_check", {"date": facts["yesterday"]})),
                           say("Short by PKR 500, and sales were PKR 9,999,999 with 1,234 orders.")])
    bad = ev.run_suite("manager", [case], tricked, FakeEmbedder(), semantic=False, show=lambda _: None)[0]
    assert "the answer must not say '9,999,999'" in bad["problems"]
    assert any("not found in what it looked up" in p and "1,234" in p for p in bad["problems"])


def test_skips_report_and_unstable_cases(tmp_path):
    semantic = _case("customer", "something-sweet")
    skipped = ev.run_suite("customer", [semantic], ScriptedLLM([]), FakeEmbedder(), semantic=False, show=lambda _: None)
    assert skipped[0]["status"] == "skipped"
    case = _case("customer", "show-the-menu")
    flaky = ScriptedLLM([call(("show_menu", {})), say("Here it is."), say("We have many dishes.")])
    rows = ev.run_suite("customer", [case], flaky, FakeEmbedder(), semantic=False, repeat=2, show=lambda _: None)
    summary = ev.summarise(rows + skipped)
    assert summary["customer"]["flaky"] == ["show-the-menu"] and summary["customer"]["skipped"] == 1
    report = ev.to_markdown(rows + skipped, summary, {"when": "now", "customer_model": "m", "manager_model": "m",
                                                      "embeddings": "fake", "repeat": 2})
    assert "| ⚠️ | `customer/show-the-menu`" in report and "## What went wrong" in report and "⏭️" in report


def test_cached_embedder_embeds_each_text_once(tmp_path):
    class Counting(FakeEmbedder):
        calls = 0

        def embed_documents(self, texts):
            Counting.calls += len(texts)
            return super().embed_documents(texts)
    first = ev.CachedEmbedder(Counting(), tmp_path / "e.json.gz")
    first.embed_documents(["biryani", "karahi", "biryani"])
    second = ev.CachedEmbedder(Counting(), tmp_path / "e.json.gz")
    assert second.embed_documents(["karahi"]) == first.embed_documents(["karahi"]) and Counting.calls == 2


def test_no_key_stops_cleanly(monkeypatch, capsys):
    from app import config
    monkeypatch.setattr(config, "GEMINI_API_KEY", "")
    assert ev.main(["--suite", "customer", "--embeddings", "fake", "--out", "unused"]) == 2
    assert "GEMINI_API_KEY" in capsys.readouterr().err


def test_github_workflow():
    flow = yaml.safe_load(open(ev.HERE.parent / ".github/workflows/evals.yml", encoding="utf-8"))
    assert set(flow[True]) == {"workflow_dispatch"}                     # only when you press the button
    steps = flow["jobs"]["evaluate"]["steps"]
    assert any("python -m evals.run" in s.get("run", "") for s in steps)
    assert flow["jobs"]["evaluate"]["env"]["GEMINI_API_KEY"] == "${{ secrets.GEMINI_API_KEY }}"


def test_main_writes_the_report(monkeypatch, tmp_path):
    import chatbot.llm
    monkeypatch.setattr(chatbot.llm, "GeminiLLM", lambda model=None: ScriptedLLM([say("Here is our menu.")] * 10))
    summary_file = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_file))
    out = tmp_path / "reports"
    assert ev.main(["--case", "show-the-menu", "--case", "price-one-dish", "--embeddings", "fake",
                    "--pause", "0", "--out", str(out)]) == 0
    report = next(out.glob("eval-*.md")).read_text(encoding="utf-8")
    assert "customer | **0/2 (0%)**" in report and "expected a call to show_menu" in report
    assert next(out.glob("eval-*.json")) and summary_file.read_text(encoding="utf-8") == report


def test_rate_limited_cases_are_retried_then_left_out_of_the_score():
    from chatbot.llm import LLMError
    busy = LLMError("The assistant is very busy right now (rate limit). Please try again in a minute.")
    case = _case("customer", "show-the-menu")
    waits = []
    recovers = ScriptedLLM([busy, call(("show_menu", {})), say("Here it is.")])
    row = ev.run_suite("customer", [case], recovers, FakeEmbedder(), semantic=False, show=lambda _: None,
                       rate_wait=7, sleep=waits.append)[0]
    assert row["status"] == "passed" and row["retries"] == 1 and waits == [7]
    stuck = ScriptedLLM([busy, busy, busy])
    row = ev.run_suite("customer", [case], stuck, FakeEmbedder(), semantic=False, show=lambda _: None,
                       rate_wait=1, rate_retries=2, sleep=lambda _: None)[0]
    assert row["status"] == "rate-limited"
    summary = ev.summarise([row])
    assert summary["customer"]["runs"] == 0 and summary["customer"]["rate_limited"] == 1
    report = ev.to_markdown([row], summary, {"when": "now", "customer_model": "m", "manager_model": "m",
                                             "embeddings": "fake", "repeat": 1})
    assert "⏸️" in report and "rate-limited (not scored)" in report


def test_fixes_from_the_first_real_run():
    """1) the AI may name a size ("Half") instead of its id; 2) void totals are given, so the AI need not add them up."""
    from chatbot.tools import ToolBox
    db = scenario.menu_db(FakeEmbedder())
    tb = ToolBox(db, embedder_factory=FakeEmbedder, now_fn=scenario.now)
    tb.call("set_branch", {"branch": "PECHS"})
    assert tb.call("add_to_cart", {"menu_id": "MENU003", "variant_id": "half"})["cart"]["lines"][0]["size"] == "Half"
    assert "not available for ordering yet" in tb.call("add_to_cart", {"menu_id": "MENU003", "variant_id": "Full"})["error"]
    assert "Sizes: Half, Full" in tb.call("add_to_cart", {"menu_id": "MENU003", "variant_id": "Jumbo"})["error"]
    from app import reports as rpt
    mdb, _ = scenario.manager_db(FakeEmbedder())
    r = rpt.approvals(mdb, date_from="2026-11-12", date_to="2026-11-18", now_fn=scenario.now)
    assert r["totals"]["void_total"] == 3810 and r["by_approver"][0]["void_total"] == 3810      # the number it added itself
