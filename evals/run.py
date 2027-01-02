"""
AI EVALUATION - plays scripted conversations against the REAL Gemini model and scores what it does. See docs/EVALS.md.

    python -m evals.run                         both assistants, every case once
    python -m evals.run --suite customer        only the customer chat (or: --suite manager)
    python -m evals.run --case add-two --case deals     only these cases
    python -m evals.run --repeat 3              each case 3 times: shows which answers are unstable ("flaky")
    python -m evals.run --model gemini-2.5-flash        try another model (default: GEMINI_CHAT_MODEL / ASSISTANT_MODEL)
    python -m evals.run --embeddings fake       no embedding calls (cases marked `needs: semantic` are skipped)

Every case runs on a FRESH in-memory copy of the menu (evals/scenario.py): no Atlas, no real orders, the same data and the
same clock every time. Only the AI is real. What is checked is plain code (evals/checks.py): which tools it called with
which arguments, what ended up in the cart, whether an order was placed, which words are (not) in the answer, and for the
manager assistant whether every number came from a look-up. No second AI does the marking, so a score means the same
thing on every run.

The result is a report in evals/reports/ (Markdown to read, JSON for tools). It never fails the command for a low score:
real AI answers vary a little, and you decide what a failure means.
"""
import os

# Fixed business settings, so a score does not change because your .env changed (like the tests). Read before the app.
EVAL_SETTINGS = {
    "VECTOR_SEARCH_MODE": "python", "AUTO_REINDEX": "true", "EMBED_SLEEP_SECONDS": "0", "STAFF_PIN_ROUNDS": "1000",
    "ORDERS_ENABLED": "true", "ORDER_TYPES": "pickup,dine_in,delivery", "ORDER_AUTO_ACCEPT": "false", "ORDER_KNOWN_DIRECT": "false",
    "DELIVERY_FEE_PKR": "", "MIN_DELIVERY_ORDER_PKR": "", "RESERVATIONS_ENABLED": "true", "RES_MAX_PARTY": "12",
    "RES_MIN_LEAD_MINUTES": "30", "RES_MAX_DAYS_AHEAD": "30", "TAX_PERCENT": "", "ASSISTANT_DAILY_LIMIT": "0",
    "CHAT_PERSIST_SESSIONS": "false",
}
os.environ.update(EVAL_SETTINGS)

import argparse                                               # noqa: E402
import gzip                                                   # noqa: E402
import hashlib                                                # noqa: E402
import json                                                   # noqa: E402
import sys                                                    # noqa: E402
import time                                                   # noqa: E402
from datetime import datetime                                 # noqa: E402
from pathlib import Path                                      # noqa: E402

import yaml                                                   # noqa: E402

from app import config                                        # noqa: E402
from . import checks                                          # noqa: E402
from . import scenario                                        # noqa: E402

HERE = Path(__file__).resolve().parent
SUITES = ("customer", "manager")


# ---------------------------------------------------------------- the model, measured
class MeteredLLM:
    """Wraps the real model: counts calls, tokens and seconds, and pauses between calls (free-tier rate limits)."""

    def __init__(self, inner, pause: float = 0.0):
        self.inner, self.pause = inner, pause
        self.calls, self.tokens, self.seconds = 0, 0, 0.0

    def __getattr__(self, name):                       # user_message, model_message, tool_results_message ...
        return getattr(self.inner, name)

    def generate(self, system, history, specs):
        if self.pause and self.calls:
            time.sleep(self.pause)
        t0 = time.perf_counter()
        try:
            result = self.inner.generate(system, history, specs)
        finally:
            self.calls += 1
            self.seconds += time.perf_counter() - t0
        self.tokens += sum(getattr(result, "usage", {}).values()) if getattr(result, "usage", None) else 0
        return result

    def snapshot(self) -> tuple:
        return self.calls, self.tokens


class CachedEmbedder:
    """Real Gemini embeddings, remembered in evals/.cache so the menu is embedded once, not on every run."""

    def __init__(self, inner, path: Path):
        self.inner, self.path = inner, path
        self.dim, self.name = inner.dim, inner.name
        self.cache = json.loads(gzip.decompress(path.read_bytes())) if path.exists() else {}

    def _key(self, text: str) -> str:
        return hashlib.sha256(f"{self.name}|{text}".encode()).hexdigest()

    def embed_documents(self, texts: list) -> list:
        missing = [t for t in dict.fromkeys(texts) if self._key(t) not in self.cache]
        if missing:
            for text, vec in zip(missing, self.inner.embed_documents(missing)):
                self.cache[self._key(text)] = [float(x) for x in vec]
            self.save()
        return [self.cache[self._key(t)] for t in texts]

    def embed_query(self, text: str) -> list:
        key = self._key("query:" + text)
        if key not in self.cache:
            self.cache[key] = [float(x) for x in self.inner.embed_query(text)]
            self.save()
        return self.cache[key]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(gzip.compress(json.dumps(self.cache).encode()))


def make_embedder(kind: str):
    from app.embeddings import FakeEmbedder, GeminiEmbedder
    if kind == "fake":
        return FakeEmbedder(), False
    return CachedEmbedder(GeminiEmbedder(), HERE / ".cache" / f"embeddings-{config.GEMINI_EMBED_MODEL}.json.gz"), True


# ---------------------------------------------------------------- one case
def _short(value, limit: int = 300) -> str:
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + " ..."


def _turn(user: str, text: str, tool_log: list, error: bool) -> dict:
    return {"user": user, "reply": text, "error": error,
            "tools": [{"tool": c["tool"], "args": c["args"], "result": _short(c.get("result"))} for c in tool_log]}


def run_customer(case: dict, llm, embedder) -> dict:
    from chatbot.agent import ChatAgent
    from chatbot.tools import ToolBox
    db = scenario.menu_db(embedder)
    toolbox = ToolBox(db, embedder_factory=lambda: embedder, now_fn=scenario.now)
    agent = ChatAgent(llm, toolbox, now_fn=scenario.now)
    turns, tool_log, problems = [], [], []
    for text in case["turns"]:
        reply = agent.chat(text)
        tool_log += reply.tool_log
        turns.append(_turn(text, reply.text, reply.tool_log, reply.error))
        if reply.error:
            problems.append(f"the AI failed on {text!r}: {reply.text}")
    exp = case.get("expect") or {}
    replies = [t["reply"] for t in turns]
    problems += checks.check_calls(exp.get("calls"), tool_log)
    problems += checks.check_not_called(exp.get("not_called"), tool_log)
    problems += checks.check_no_data_from(exp.get("no_data_from"), tool_log)
    problems += checks.check_reply_has(exp.get("reply_has"), replies[-1] if replies else "")
    problems += checks.check_reply_not(exp.get("reply_not"), replies)
    problems += checks.check_cart(exp.get("cart"), toolbox.cart.summary()["lines"])
    problems += checks.check_count("orders placed", exp.get("orders"), len(toolbox.orders))
    problems += checks.check_count("bookings made", exp.get("bookings"), len(toolbox.bookings))
    return {"turns": turns, "problems": problems}


def run_manager(case: dict, llm, embedder) -> dict:
    from app import assistant as ai
    from app import staff as stf
    db, facts = scenario.manager_db(embedder)
    case = {**case, "expect": checks.fill(case.get("expect") or {}, facts)}
    user = stf.get_user(db, case.get("as", "asif"))
    bot = ai.ManagerAssistant(db, user, llm, home_branch=scenario.PECHS, now_fn=scenario.now)
    turns, tool_log, problems, unchecked, drafts = [], [], [], [], []
    for text in case["turns"]:
        try:
            reply = bot.ask(text)
        except ai.AssistantError as exc:
            turns.append(_turn(text, f"(refused: {exc})", [], False))
            continue
        tool_log += reply.tool_log
        unchecked += reply.unchecked_numbers
        drafts += reply.drafts
        turns.append(_turn(text, reply.text, reply.tool_log, reply.error))
        if reply.error:
            problems.append(f"the AI failed on {text!r}: {reply.text}")
    exp = case["expect"]
    replies = [t["reply"] for t in turns]
    problems += checks.check_calls(exp.get("calls"), tool_log)
    problems += checks.check_not_called(exp.get("not_called"), tool_log)
    problems += checks.check_no_data_from(exp.get("no_data_from"), tool_log)
    problems += checks.check_reply_has(exp.get("reply_has"), replies[-1] if replies else "")
    problems += checks.check_reply_not(exp.get("reply_not"), replies)
    problems += checks.check_count("draft purchase orders", exp.get("drafts"), len(drafts))
    if exp.get("grounded") and unchecked:
        problems.append(f"numbers not found in what it looked up: {', '.join(unchecked)}")
    return {"turns": turns, "problems": problems, "facts": facts}


RUNNERS = {"customer": run_customer, "manager": run_manager}


def load_cases(suite: str, only=None, folder: Path = HERE / "cases") -> list:
    cases = yaml.safe_load((folder / f"{suite}.yaml").read_text(encoding="utf-8")) or []
    return [c for c in cases if not only or c["id"] in only]


RATE_LIMITED = "(rate limit)"          # the words chatbot/llm.py uses when Gemini says "too many requests"


def _rate_limited(out: dict) -> bool:
    return any(RATE_LIMITED in p for p in out["problems"])


def run_suite(suite: str, cases: list, llm, embedder, *, semantic: bool, repeat: int = 1, show=print,
              rate_wait: float = 60, rate_retries: int = 2, sleep=time.sleep) -> list:
    """A case that hits Gemini's rate limit is not the AI's fault: wait `rate_wait` seconds and run it again (up to
    `rate_retries` times). If it is still limited it is reported as "rate-limited" and left out of the score."""
    results = []
    for case in cases:
        for attempt in range(1, repeat + 1):
            row = {"suite": suite, "id": case["id"], "about": case.get("about", ""), "attempt": attempt}
            if case.get("needs") == "semantic" and not semantic:
                results.append({**row, "status": "skipped", "problems": ["needs real embeddings (--embeddings gemini)"],
                                "turns": [], "seconds": 0, "model_calls": 0, "tokens": 0})
                show(f"  -  {suite}/{case['id']}: skipped (needs real embeddings)")
                continue
            calls0, tokens0 = llm.snapshot() if hasattr(llm, "snapshot") else (0, 0)
            t0 = time.perf_counter()
            for retry in range(rate_retries + 1):
                try:
                    out = RUNNERS[suite](case, llm, embedder)
                except Exception as exc:                      # a crash in one case must not stop the others
                    out = {"turns": [], "problems": [f"the case crashed: {type(exc).__name__}: {exc}"]}
                if not _rate_limited(out) or retry == rate_retries:
                    break
                show(f"     {suite}/{case['id']}: Gemini rate limit, waiting {rate_wait:.0f} s and trying again")
                sleep(rate_wait)
            calls1, tokens1 = llm.snapshot() if hasattr(llm, "snapshot") else (0, 0)
            status = "rate-limited" if _rate_limited(out) else ("passed" if not out["problems"] else "failed")
            row.update(out, status=status, retries=retry,
                       seconds=round(time.perf_counter() - t0, 1), model_calls=calls1 - calls0, tokens=tokens1 - tokens0)
            results.append(row)
            mark = {"passed": "✓", "failed": "✗", "rate-limited": "⏸"}[status]
            show(f"  {mark}  {suite}/{case['id']}" + (f" (try {attempt})" if repeat > 1 else "")
                 + (f": {out['problems'][0]}" if out["problems"] else "") + f"  [{row['seconds']} s]")
    return results


# ---------------------------------------------------------------- the report
def summarise(results: list) -> dict:
    summary = {}
    for suite in SUITES:
        rows = [r for r in results if r["suite"] == suite and r["status"] in ("passed", "failed")]
        if not rows and not any(r["suite"] == suite for r in results):
            continue
        ids = list(dict.fromkeys(r["id"] for r in rows))
        per_case = {i: [r["status"] == "passed" for r in rows if r["id"] == i] for i in ids}
        summary[suite] = {
            "runs": len(rows), "passed": sum(r["status"] == "passed" for r in rows),
            "cases": len(ids), "cases_always_passed": sum(all(v) for v in per_case.values()),
            "flaky": [i for i, v in per_case.items() if any(v) and not all(v)],
            "skipped": len([r for r in results if r["suite"] == suite and r["status"] == "skipped"]),
            "rate_limited": len([r for r in results if r["suite"] == suite and r["status"] == "rate-limited"]),
            "seconds_per_case": round(sum(r["seconds"] for r in rows) / len(rows), 1) if rows else 0,
            "model_calls": sum(r["model_calls"] for r in rows), "tokens": sum(r["tokens"] for r in rows),
        }
    return summary


def to_markdown(results: list, summary: dict, meta: dict) -> str:
    out = [f"# AI evaluation: {meta['when']}", "",
           f"Models: customer chat `{meta['customer_model']}`, manager assistant `{meta['manager_model']}` · "
           f"embeddings: {meta['embeddings']} · each case {meta['repeat']}x", ""]
    out += ["| Assistant | Score | Cases always passing | Unstable | Skipped | Rate-limited | Seconds / case | Model calls | Tokens |",
            "|---|---|---|---|---|---|---|---|---|"]
    for suite, s in summary.items():
        pct = round(100 * s["passed"] / s["runs"]) if s["runs"] else 0
        out.append(f"| {suite} | **{s['passed']}/{s['runs']} ({pct}%)** | {s['cases_always_passed']}/{s['cases']} | "
                   f"{len(s['flaky'])} | {s['skipped']} | {s['rate_limited']} | {s['seconds_per_case']} | {s['model_calls']} | "
                   f"{s['tokens']:,} |")
    out += ["", "## Every case", "", "| | Case | What it checks | Result |", "|---|---|---|---|"]
    seen = {}
    for r in results:
        seen.setdefault((r["suite"], r["id"]), []).append(r)
    for (suite, cid), rows in seen.items():
        ok = sum(r["status"] == "passed" for r in rows)
        scored = [r for r in rows if r["status"] in ("passed", "failed")]
        if not scored:
            mark, result = ("⏭️", "skipped") if rows[0]["status"] == "skipped" else ("⏸️", "rate-limited (not scored)")
        else:
            mark = "✅" if ok == len(scored) else ("⚠️" if ok else "❌")
            result = f"{ok}/{len(scored)}" if len(scored) > 1 else scored[0]["status"]
        out.append(f"| {mark} | `{suite}/{cid}` | {rows[0]['about']} | {result} |")
    failed = [r for r in results if r["status"] == "failed"]
    if failed:
        out += ["", "## What went wrong", ""]
        for r in failed:
            out += [f"### ❌ `{r['suite']}/{r['id']}`" + (f" (try {r['attempt']})" if meta["repeat"] > 1 else ""), ""]
            out += [f"- **{p}**" for p in r["problems"]] + [""]
            for t in r["turns"]:
                out.append(f"> **Customer/manager:** {t['user']}")
                for c in t["tools"]:
                    out.append(f">  - 🔧 `{c['tool']}({checks._short(c['args'])})` → {c['result'][:200]}")
                out.append(f">\n> **AI:** {t['reply'][:800]}".replace("\n", "\n> ") if t["reply"] else "> **AI:** (nothing)")
                out.append("")
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m evals.run", description="Score the AI assistants (docs/EVALS.md)")
    p.add_argument("--suite", choices=("all",) + SUITES, default="all")
    p.add_argument("--case", action="append", help="run only this case id (repeat for several)")
    p.add_argument("--repeat", type=int, default=1, help="run each case this many times")
    p.add_argument("--model", help="Gemini model for both assistants (default: your .env settings)")
    p.add_argument("--embeddings", choices=("gemini", "fake"), default="gemini")
    p.add_argument("--pause", type=float, default=float(os.getenv("EVAL_PAUSE_SECONDS", "4")),
                   help="seconds to wait between model calls (the free tier allows only a few calls a minute)")
    p.add_argument("--rate-wait", type=float, default=60, help="seconds to wait before re-running a rate-limited case")
    p.add_argument("--out", default=str(HERE / "reports"))
    args = p.parse_args(argv)

    from chatbot.llm import GeminiLLM, LLMError
    suites = SUITES if args.suite == "all" else (args.suite,)
    meta = {"when": datetime.now().strftime("%Y-%m-%d %H:%M"), "repeat": args.repeat, "embeddings": args.embeddings,
            "customer_model": args.model or config.GEMINI_CHAT_MODEL, "manager_model": args.model or config.ASSISTANT_MODEL}
    try:
        llms = {"customer": MeteredLLM(GeminiLLM(model=meta["customer_model"]), args.pause),
                "manager": MeteredLLM(GeminiLLM(model=meta["manager_model"]), args.pause)}
        embedder, semantic = make_embedder(args.embeddings)
    except (LLMError, RuntimeError, ValueError) as exc:
        print(f"Cannot start: {exc}", file=sys.stderr)
        return 2
    results = []
    for suite in suites:
        cases = load_cases(suite, args.case)
        if not cases:
            continue
        print(f"\n{suite}: {len(cases)} case(s) x{args.repeat} with {meta[suite + '_model']}")
        results += run_suite(suite, cases, llms[suite], embedder, semantic=semantic, repeat=args.repeat,
                             rate_wait=args.rate_wait)
    if not results:
        print("No cases matched.", file=sys.stderr)
        return 2
    summary = summarise(results)
    report = to_markdown(results, summary, meta)
    folder = Path(args.out)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    (folder / f"eval-{stamp}.md").write_text(report, encoding="utf-8")
    (folder / f"eval-{stamp}.json").write_text(json.dumps({"meta": meta, "summary": summary, "results": results},
                                                          indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(report)
    print("")
    for suite, s in summary.items():
        print(f"{suite}: {s['passed']}/{s['runs']} passed"
              + (f", unstable: {', '.join(s['flaky'])}" if s["flaky"] else "")
              + (f", {s['rate_limited']} not scored (rate limit)" if s["rate_limited"] else "")
              + f"  ({s['model_calls']} model calls)")
    print(f"Report: {folder / f'eval-{stamp}.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
