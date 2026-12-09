"""
Which dish pictures belong under an answer?

The rule is deliberately simple and does not depend on the model: a picture is shown only if the dish was looked up during this
turn (search / details / availability / add-to-cart) AND its name appears in the answer text. So the customer never sees a picture
of something the answer did not mention. Pictures appear in the order the dishes are mentioned, at most `limit` of them.
"""
import re

LOOKUP_TOOLS = {"search_menu", "get_item_details", "check_availability", "add_to_cart"}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9؀-ۿ]+", " ", (text or "").lower()).strip()


def _looked_up(tool_log: list) -> dict:
    """menu_id -> dish name, for every dish that appeared in this turn's tool results."""
    found: dict = {}
    for entry in tool_log or []:
        if entry.get("tool") not in LOOKUP_TOOLS:
            continue
        result = entry.get("result") or {}
        if not isinstance(result, dict) or result.get("error"):
            continue
        rows = list(result.get("results") or result.get("items") or [])
        rows.append(result)
        for row in rows:
            if isinstance(row, dict) and row.get("menu_id") and (row.get("name") or row.get("dish")):
                found.setdefault(row["menu_id"], row.get("name") or row.get("dish"))
    return found


def pick_dishes(tool_log: list, answer: str, limit: int = 3, has_picture=None) -> list:
    """[{"menu_id", "name"}] to show under `answer`. `has_picture(menu_id)` optionally filters out dishes with no stored picture."""
    text = _norm(answer)
    hits = []
    for menu_id, name in _looked_up(tool_log).items():
        n = _norm(name)
        pos = text.find(n) if n else -1
        if pos >= 0 and (has_picture is None or has_picture(menu_id)):
            hits.append((pos, menu_id, name))
    hits.sort()
    return [{"menu_id": m, "name": n} for _, m, n in hits[:limit]]
