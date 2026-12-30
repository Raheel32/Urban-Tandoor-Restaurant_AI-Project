"""
Read-only access to the restaurant data, with a short cache, plus text matching for dish names.

Matching is deliberately forgiving: customers type "chikkan biryani", "zinger burgar" or "bbq platter".
Names and the aliases stored in the data (English + Roman Urdu) are compared exactly, by containment,
by shared words and by fuzzy similarity. The semantic (embedding) search is added on top in tools.py.
"""
import re
import time
from difflib import SequenceMatcher

from app import menu_settings

STOPWORDS = {"the", "a", "an", "of", "for", "with", "and", "please", "price", "cost", "how", "much", "is", "what",
             "tell", "me", "about", "do", "you", "have", "i", "want", "like", "to", "in", "on", "kya", "hai", "ka",
             "ki", "ke", "mein", "aap", "batao", "chahiye", "kitne", "qeemat", "recipe", "ingredients", "menu"}


def tokens(text: str) -> list:
    return re.sub(r"[^a-z0-9\u0600-\u06ff]+", " ", (text or "").lower()).split()


def keyword_score(query: str, item: dict) -> float:
    """0..1 - how well does `query` match this dish's name / aliases (and, weaker, its description)?"""
    q_tokens = [t for t in tokens(query) if t not in STOPWORDS] or tokens(query)
    if not q_tokens:
        return 0.0
    q = " ".join(q_tokens)
    names = [item["item_name"]] + [a["customer_phrase"] for a in item.get("aliases", [])]
    best = 0.0
    for name in names:
        n_tokens = tokens(name)
        n = " ".join(n_tokens)
        if not n:
            continue
        if q == n:
            return 1.0
        if len(q) >= 3 and (q in n or n in q):
            best = max(best, 0.9)
        coverage = len(set(q_tokens) & set(n_tokens)) / len(set(q_tokens))
        best = max(best, 0.85 * coverage)
        ratio = SequenceMatcher(None, q, n).ratio()
        if ratio >= 0.8:
            best = max(best, 0.9 * ratio)
    context = set(tokens(" ".join(filter(None, [item.get("description"), item.get("category")]))))
    if context:
        best = max(best, 0.5 * len(set(q_tokens) & context) / len(set(q_tokens)))
    return best


def is_vegetarian_hint(hint: str | None) -> bool | None:
    if not hint:
        return None
    h = hint.lower()
    if h.startswith("non"):
        return False
    return True if ("vegetarian" in h) else None


class Catalog:
    def __init__(self, db, ttl_seconds: float = 30.0, clock=time.monotonic):
        self.db, self.ttl, self.clock = db, ttl_seconds, clock
        self._cache: dict = {}

    def _cached(self, key, loader):
        hit = self._cache.get(key)
        if hit and self.clock() - hit[0] < self.ttl:
            return hit[1]
        data = loader()
        self._cache[key] = (self.clock(), data)
        return data

    def invalidate(self) -> None:
        self._cache.clear()

    def items(self) -> list:
        return self._cached("items", lambda: [i for i in self.db["menu_items"].find({}).sort("_id")
                                               if not menu_settings.is_hidden(i)])

    def get(self, menu_id: str) -> dict | None:
        return next((i for i in self.items() if i["_id"] == menu_id), None)

    def show_coming_soon(self) -> bool:
        """Staff app -> Menu: are "Coming soon" dishes shown to customers? (app/menu_settings.py)"""
        return self._cached("menu_settings", lambda: menu_settings.show_coming_soon(self.db))

    def branches(self) -> list:
        return self._cached("branches", lambda: list(self.db["branches"].find({}).sort("_id")))

    def branch(self, branch_id: str) -> dict | None:
        return next((b for b in self.branches() if b["_id"] == branch_id), None)

    def categories(self) -> list:
        return self._cached("categories", lambda: list(self.db["categories"].find({}).sort("sort_order")))

    def deals(self) -> list:
        return self._cached("deals", lambda: list(self.db["deals"].find({}).sort("_id")))

    def rules(self) -> list:
        return self._cached("rules", lambda: list(self.db["service_rules"].find({}).sort("_id")))

    def best_by_name(self, text: str, minimum: float = 0.9) -> dict | None:
        scored = sorted(((keyword_score(text, i), i) for i in self.items()), key=lambda t: -t[0])
        return scored[0][1] if scored and scored[0][0] >= minimum else None
