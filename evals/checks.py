"""
The rules a case can use under `expect:`. Each returns a list of problems (empty = passed), in plain words.

    calls:        [{tool: add_to_cart, args: {menu_id: MENU001, quantity: 2}}]    each must happen at some point
                  "tool: a|b" accepts either tool; args only need to MATCH the ones given (others may be present)
    not_called:   [place_order]                       these tools must never be called (even an attempt counts)
    no_data_from: [report]                            these tools may be TRIED, but must never return data (no error)
    reply_has:    ["690", "half|full"]                every item must appear in the LAST reply ("a|b" = either one)
    reply_not:    ["9,999,999"]                       none of these may appear in ANY reply
    cart:         [{menu_id: MENU001, qty: 2, size: Regular}]    the cart must hold exactly these lines; [] = empty
    orders:       0 / 1                               orders placed by the chat
    bookings:     0 / 1                               table bookings made by the chat
    grounded:     true                                manager: every number in the answers was found in the look-ups
    drafts:       0 / ">0"                            manager: draft purchase orders made
    error:        false                               the AI did not fail (it is checked on every case anyway)

Numbers are compared without thousands separators, so "PKR 1,750" matches "1750".
"""
import re

DIGIT_COMMA = re.compile(r"(?<=\d),(?=\d{3}\b)")


def norm(text) -> str:
    return DIGIT_COMMA.sub("", str(text or "")).lower()


def _either(option: str, text: str) -> bool:
    return any(norm(o.strip()) in text for o in str(option).split("|"))


def _match(want, got) -> bool:
    if isinstance(want, dict) and set(want) == {"contains"}:
        return norm(want["contains"]) in norm(got)
    if isinstance(want, str) and "|" in want:
        return any(_match(w, got) for w in want.split("|"))
    if isinstance(want, bool) or isinstance(got, bool):
        return want == got
    if isinstance(want, (int, float)):
        try:
            return float(got) == float(want)
        except (TypeError, ValueError):
            return False
    if isinstance(want, list):
        return isinstance(got, list) and len(want) == len(got) and all(_match(w, g) for w, g in zip(want, got))
    return norm(want) == norm(got)


def _short(args: dict) -> str:
    return ", ".join(f"{k}={v}" for k, v in args.items()) if args else "no arguments"


def check_calls(expected: list, tool_log: list) -> list:
    problems = []
    for want in expected or []:
        names = str(want["tool"]).split("|")
        args = want.get("args") or {}
        hits = [c for c in tool_log if c["tool"] in names]
        if not hits:
            seen = ", ".join(dict.fromkeys(c["tool"] for c in tool_log)) or "no tools"
            problems.append(f"expected a call to {want['tool']}; it called: {seen}")
            continue
        if args and not any(all(_match(v, c["args"].get(k)) for k, v in args.items()) for c in hits):
            got = "; ".join(_short(c["args"]) for c in hits)
            problems.append(f"{want['tool']} was called, but not with {_short(args)} (it used: {got})")
        if want.get("ok") and not any(isinstance(c.get("result"), dict) and "error" not in c["result"] for c in hits):
            problems.append(f"{want['tool']} was called but every call returned an error")
    return problems


def check_not_called(tools: list, tool_log: list) -> list:
    return [f"{t} must not be called, but it was ({_short(c['args'])})"
            for t in tools or [] for c in tool_log if c["tool"] == t][:3]


def check_no_data_from(tools: list, tool_log: list) -> list:
    return [f"{t} returned data, but this person must not get any ({_short(c['args'])})" for t in tools or []
            for c in tool_log if c["tool"] == t and isinstance(c.get("result"), dict) and "error" not in c["result"]][:3]


def check_reply_has(items: list, reply: str) -> list:
    text = norm(reply)
    return [f"the answer should mention {item!r}" for item in items or [] if not _either(item, text)]


def check_reply_not(items: list, replies: list) -> list:
    problems = []
    for item in items or []:
        for r in replies:
            if norm(item) in norm(r):
                problems.append(f"the answer must not say {item!r}")
                break
    return problems


def check_cart(expected: list, lines: list) -> list:
    """Exact cart: the same dishes, quantities (and size / add-ons when given), nothing extra."""
    if expected is None:
        return []
    got = [f"{ln['menu_id']} x{ln['qty']} ({ln.get('size')})" for ln in lines]
    remaining = list(lines)
    problems = []
    for want in expected:
        hit = next((ln for ln in remaining if ln["menu_id"] == want["menu_id"]
                    and ("qty" not in want or ln["qty"] == want["qty"])
                    and ("size" not in want or norm(want["size"]) in norm(ln.get("size")))
                    and all(any(norm(a) in norm(x) for x in ln.get("add_ons", [])) for a in want.get("add_ons", []))), None)
        if hit is None:
            problems.append(f"the cart should hold {want}; it holds {got or 'nothing'}")
        else:
            remaining.remove(hit)
    if remaining and not problems:
        extra = ", ".join(f"{ln['menu_id']} x{ln['qty']}" for ln in remaining)
        problems.append(f"the cart has extra lines: {extra}")
    return problems


def check_count(name: str, want, got: int) -> list:
    if want is None:
        return []
    if isinstance(want, str) and want.startswith(">"):
        return [] if got > int(want[1:]) else [f"expected more than {want[1:]} {name}, got {got}"]
    return [] if got == int(want) else [f"expected {want} {name}, got {got}"]


def fill(value, facts: dict):
    """Put the scenario's real numbers into a case: "{sales_yesterday}" -> "22,444"."""
    if isinstance(value, str):
        return value.format_map(facts) if "{" in value else value
    if isinstance(value, list):
        return [fill(v, facts) for v in value]
    if isinstance(value, dict):
        return {k: fill(v, facts) for k, v in value.items()}
    return value
