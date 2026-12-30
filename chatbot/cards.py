"""
CARDS - the picture cards shown under an answer in the chat page.

    menu    the menu as picture cards, one category at a time, with an "Add" button per dish  (tool: show_menu)
    review  "please check your order": every dish with its picture, quantity and price      (tool: review_order)
    order   the receipt after placing: order number, live status, every dish with its picture (tool: place_order)

Like gallery.py, the decision is made from what the TOOLS did in this turn, never from the model's words, so a card can
never show an order that was not reviewed or placed. A card is small (ids and numbers, no pictures) and is saved with the
conversation, so a receipt is still there after a page refresh. The pictures come from menu_images when the card is drawn.

This file has no Streamlit code, so it can be tested on its own; streamlit_app.py draws the cards.
"""
from app.availability import branch_stock, max_portions, status_for

KINDS = ("menu", "review", "order")
STATUS_TEXT = {"AVAILABLE": None, "LOW": "Only a few left", "OUT_OF_STOCK": "Sold out", "DISABLED": "Coming soon",
               "NO_RECIPE": None, "NOT_HERE": "Not at this branch", "PAUSED": "Not available right now"}


# ---------------------------------------------------------------- which card does this answer get?
def card_for_turn(tool_log: list, cart_summary: dict | None = None) -> dict | None:
    """The one card to show under this answer, or None. A placed order wins over a review, a review over a menu."""
    ok = [e for e in tool_log or [] if isinstance(e.get("result"), dict) and not e["result"].get("error")]
    placed = next((e for e in reversed(ok) if e["tool"] == "place_order" and e["result"].get("placed")), None)
    if placed:
        return {"kind": "order", "order_no": placed["result"]["order"]["order_no"]}
    review = next((e for e in reversed(ok) if e["tool"] == "review_order" and e["result"].get("review")), None)
    if review and cart_summary and cart_summary.get("lines"):
        r = review["result"]["review"]
        return {"kind": "review", "order_type": r.get("order_type"), "branch": r.get("branch"),
                "lines": [{"menu_id": ln.get("menu_id"), "item": ln["item"], "qty": ln["qty"], "size": ln.get("size"),
                           "add_ons": ln.get("add_ons") or [], "line_total_pkr": ln["line_total_pkr"],
                           **({"includes": ln["includes"]} if ln.get("includes") else {})}
                          for ln in cart_summary["lines"]],
                "subtotal_pkr": r.get("subtotal_pkr"), "delivery_fee_pkr": r.get("delivery_fee_pkr"),
                "total_pkr": r.get("total_pkr"), "points_used": (r.get("points") or {}).get("used") or None, "promo": r.get("promo")}
    menu = next((e for e in reversed(ok) if e["tool"] == "show_menu" and e["result"].get("shown")), None)
    if menu:
        return {"kind": "menu", "category": menu["result"].get("category")}
    return None


def clean_card(card) -> dict | None:
    """Check a card read back from a saved session (it is data from outside: keep only what the page needs)."""
    if not isinstance(card, dict) or card.get("kind") not in KINDS:
        return None
    if card["kind"] == "order":
        no = str(card.get("order_no") or "")
        return {"kind": "order", "order_no": no} if no.startswith("ORD-") and len(no) <= 20 else None
    if card["kind"] == "menu":
        cat = card.get("category")
        return {"kind": "menu", "category": str(cat)[:60] if cat else None}
    lines = []
    for ln in (card.get("lines") or [])[:30]:
        if isinstance(ln, dict) and ln.get("item"):
            lines.append({"menu_id": str(ln.get("menu_id") or "")[:20] or None, "item": str(ln["item"])[:80],
                          "qty": int(ln.get("qty") or 1), "size": str(ln.get("size") or "")[:40],
                          "add_ons": [str(a)[:40] for a in (ln.get("add_ons") or [])][:10],
                          "line_total_pkr": float(ln.get("line_total_pkr") or 0),
                          **({"includes": [str(x)[:60] for x in ln["includes"]][:12]}
                             if isinstance(ln.get("includes"), list) else {})})
    if not lines:
        return None
    return {"kind": "review", "order_type": str(card.get("order_type") or "")[:20], "branch": str(card.get("branch") or "")[:40],
            "lines": lines, **{k: card.get(k) for k in ("subtotal_pkr", "delivery_fee_pkr", "total_pkr", "points_used")
                               if isinstance(card.get(k), (int, float))},
            **({"promo": {"code": str(promo["code"])[:20], "discount_pkr": promo["discount_pkr"]}} if isinstance(promo := card.get("promo"), dict)
               and promo.get("code") and isinstance(promo.get("discount_pkr"), (int, float)) else {})}


# ---------------------------------------------------------------- the menu
def _veg(item: dict) -> bool:
    """Only a CONFIRMED vegetarian dish. "Vegetarian candidate — verify recipe" is a guess (it is on the Zinger Burger too),
    and somebody who eats no meat relies on this label. Confirm a dish by changing its dietary_hint to "Vegetarian"."""
    hint = str(item.get("dietary_hint") or "").lower()
    return hint.startswith("veg") and "candidate" not in hint and "verify" not in hint


def menu_sections(catalog, db, branch_id: str | None) -> list:
    """[{"category", "description", "items": [{menu_id, name, description, price_pkr, veg, status, note, can_add}]}]
    in menu order. With a branch: that branch's prices and live stock. Without one: base prices, nothing can be added."""
    stock = branch_stock(db, branch_id) if branch_id else {}
    hide_soon = not catalog.show_coming_soon()          # staff app -> Menu: hide the dishes that can't be ordered yet
    by_category: dict = {}
    for item in catalog.items():                        # drafts are listed too ("Coming soon"), as the assistant may describe them
        offer = next((b for b in item.get("branches", []) if b["branch_id"] == branch_id), None) if branch_id else None
        if branch_id and offer is None:
            status = "NOT_HERE"
        elif branch_id:
            status = status_for(offer.get("enabled_for_order"), max_portions(item.get("recipe", []), stock))
        elif str(item.get("catalog_status") or "Active") != "Active":
            status = "DISABLED"
        elif item.get("branches") and all(b.get("enabled_for_order") == "Paused" for b in item["branches"]):
            status = "PAUSED"                           # switched off everywhere
        else:
            status = "AVAILABLE"
        if hide_soon and status == "DISABLED":
            continue
        price = (offer or {}).get("price_pkr") or item.get("base_price_pkr")
        by_category.setdefault(item.get("category_id"), []).append({
            "menu_id": item["menu_id"], "name": item["item_name"], "description": item.get("description") or "",
            "price_pkr": price, "veg": _veg(item), "special": bool(item.get("chef_special")), "status": status, "note": STATUS_TEXT.get(status),
            "can_add": bool(branch_id) and status in ("AVAILABLE", "LOW", "NO_RECIPE")})
    sections = []
    for cat in sorted(catalog.categories(), key=lambda c: c.get("sort_order") or 99):
        items = by_category.get(cat["category_id"])
        if items and (cat.get("status") or "Active") == "Active":
            items.sort(key=lambda i: (not i["can_add"] and bool(branch_id), i["name"]))   # orderable dishes first
            sections.append({"category": cat["category_name"], "description": cat.get("customer_description") or "",
                             "items": items})
    return sections


def menu_overview(sections: list) -> list:
    """What the AI model is told (short, so it does not read out 118 dishes): categories, counts and lowest prices."""
    return [{"category": s["category"], "dishes": len(s["items"]),
             "orderable_now": sum(i["can_add"] for i in s["items"]),
             "from_pkr": min((i["price_pkr"] for i in s["items"] if i["price_pkr"]), default=None)} for s in sections]


def find_category(sections: list, text: str | None) -> str | None:
    """'bbq' -> 'BBQ', 'pizza' -> 'Pizza & Italian'. None if nothing matches."""
    wanted = " ".join(str(text or "").lower().split())
    if not wanted:
        return None
    for s in sections:
        if s["category"].lower() == wanted:
            return s["category"]
    hits = [s["category"] for s in sections if wanted in s["category"].lower() or s["category"].lower() in wanted]
    return hits[0] if len(hits) == 1 else None


# ---------------------------------------------------------------- the receipt
def order_lines(order: dict) -> list:
    """The placed order's lines in the same shape as a review card's lines."""
    return [{"menu_id": ln.get("menu_id"), "item": ln["item_name"], "qty": ln["qty"], "size": ln.get("size") or "",
             "add_ons": [a["name"] for a in ln.get("add_ons") or []], "line_total_pkr": ln["line_total_pkr"],
             **({"includes": [f"{p['qty']} x {p['item_name']}" for p in ln["parts"]]} if ln.get("parts") else {})}
            for ln in order.get("lines", [])]
