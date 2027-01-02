"""
QUICK REPLIES and the UPSELL for the customer app (see docs/APP_API.md). Plain rules, no AI call, so they are free, fast and
always the same for the same cart.

Quick replies are buttons under the last answer. Each one says what the app should do when it is tapped:
    {"label": "Checkout", "action": "checkout"}
    {"label": "Haan, place karo", "action": "send", "value": "Haan, place karo"}   send the text as a chat message
    {"label": "Points: Rs 200 off", "action": "points", "value": "yes"}            use loyalty points on this summary ("no": don't)
    {"label": "Haan, add karo", "action": "add", "value": "MENU029"}               add this dish (no AI call)
    {"label": "PECHS", "action": "branch", "value": "UTG-KHI-001"}                 choose this branch
    actions: send | add | branch | menu | checkout | track | dismiss

The upsell is ONE suggestion after something was added: a drink when the cart has food but no drink, else a dessert when it
has food and a drink but no dessert. It is a dish that can really be ordered right now at that branch, costs at least
UPSELL_MIN_PKR (so not water or tea), and is the branch's best seller of that kind over the last 30 days (cheapest first
when there are no sales yet). At most one drink and one dessert are suggested per chat, so "Nahi shukriya" is respected.
Among those, the dish people order TOGETHER with what is already in the cart comes first ("goes well with", from the branch's
real orders: app/pairings.py, docs/PAIRINGS.md); with too little order history the best seller is suggested as before.
"""
import re
from collections import Counter
from datetime import timedelta

from app import config
from app.orders import ORDERS
from . import cards
from .clock import now_pkt
from .imagestore import OUR_PHOTOS, ImageStore

DRINK_WORDS = ("bever", "drink")
DESSERT_WORDS = ("dessert", "sweet")
UPSELL_TEXT = {"drink": "Saath mein kuch peene ko?", "dessert": "Meetha bhi ho jaye?"}
GOES_WITH_TEXT = "{dish} ke saath log aksar {name} lete hain. Aap bhi?"


def kind_of(category: str | None) -> str:
    name = str(category or "").lower()
    if any(w in name for w in DRINK_WORDS):
        return "drink"
    if any(w in name for w in DESSERT_WORDS):
        return "dessert"
    return "food"


def best_sellers(db, branch_id: str | None, days: int = 30, now_fn=now_pkt) -> Counter:
    """{menu_id: portions sold} at this branch over the last `days` days (cancelled and rejected orders do not count)."""
    since = (now_fn() - timedelta(days=days)).date().isoformat()
    query = {"business_date": {"$gte": since}, "status": {"$nin": ["CANCELLED", "REJECTED"]}}
    if branch_id:
        query["branch_id"] = branch_id
    sold: Counter = Counter()
    for order in db[ORDERS].find(query, {"lines.menu_id": 1, "lines.qty": 1}).limit(3000):
        for ln in order.get("lines") or []:
            sold[ln.get("menu_id")] += int(ln.get("qty") or 0)
    return sold


LEADS = ("karahi", "biryani", "kabab")                     # what this restaurant is known for: one of each comes first
SIDE_WORDS = re.compile(r"\b(naan|roti|puri|paratha|raita|salad|fries|eggs?)\b", re.I)


def popular(db, sections: list, branch_id: str | None, limit: int = 4, now_fn=now_pkt) -> list:
    """menu_ids for "Popular right now": real meals that can be ordered now. First the best-selling karahi, biryani and kabab,
    then the other best sellers. Drinks, desserts, breakfast and breads sell with every order, so by numbers alone they would
    always win: they are only used when there is nothing else, desserts before drinks. Between dishes, one with a real photo
    comes first; between dishes that sell the same, the chef's special."""
    orderable = [{**i, "category": s["category"]} for s in sections for i in s["items"]
                 if i["can_add"] or not branch_id and i["status"] == "AVAILABLE"]
    sold = best_sellers(db, branch_id, now_fn=now_fn)
    photos = ImageStore(db).real()
    meal = lambda i: (kind_of(i["category"]) == "food" and "breakfast" not in str(i["category"]).lower()      # noqa: E731
                      and not SIDE_WORDS.search(i["name"]))
    ranked = sorted(orderable, key=lambda i: (not meal(i), ("food", "dessert", "drink").index(kind_of(i["category"])), i["name"].lower() not in OUR_PHOTOS and i["menu_id"] not in photos,
                                              -sold.get(i["menu_id"], 0), not i.get("special")))
    first = [next((i for i in ranked if word in i["name"].lower() and meal(i)), None) for word in LEADS]
    ids = [i["menu_id"] for i in first if i] + [i["menu_id"] for i in ranked]
    return list(dict.fromkeys(ids))[:limit]


def upsell(db, catalog, cart, offered=(), now_fn=now_pkt) -> dict | None:
    """The one dish to suggest now, or None. `offered` = menu_ids already suggested in this chat."""
    if not cart.branch_id or not cart.lines:
        return None
    in_cart = {ln.menu_id for ln in cart.lines if not ln.deal} | {p["menu_id"] for ln in cart.lines if ln.deal
                                                                   for p in ln.deal["parts"]}   # a deal's drink counts
    kinds = {kind_of((catalog.get(m) or {}).get("category")) for m in in_cart}
    if "food" not in kinds:
        return None
    want = "drink" if "drink" not in kinds else "dessert" if "dessert" not in kinds else None
    if want is None or want in {kind_of((catalog.get(m) or {}).get("category")) for m in offered}:
        return None                                  # at most ONE drink and ONE dessert suggestion per chat
    sections = cards.menu_sections(catalog, db, cart.branch_id)
    choices = [i for s in sections if kind_of(s["category"]) == want for i in s["items"]
               if i["can_add"] and i["menu_id"] not in in_cart and i["menu_id"] not in set(offered)
               and float(i["price_pkr"] or 0) >= config.UPSELL_MIN_PKR]
    if not choices:
        return None
    goes = goes_with(db, cart.branch_id, in_cart, [i["menu_id"] for i in choices], now_fn=now_fn)
    sold = best_sellers(db, cart.branch_id, now_fn=now_fn)
    best = sorted(choices, key=lambda i: (-(goes.get(i["menu_id"]) or {}).get("share", 0),
                                          -sold.get(i["menu_id"], 0), float(i["price_pkr"] or 0), i["name"]))[0]
    pair = goes.get(best["menu_id"])
    out = {"menu_id": best["menu_id"], "name": best["name"], "price_pkr": best["price_pkr"], "kind": want,
           "text": UPSELL_TEXT[want], "reason": "best_seller"}
    if pair:                                           # "Goes well with": people order these together (docs/PAIRINGS.md)
        with_name = (catalog.get(pair["with"]) or {}).get("item_name") or "this"
        out.update({"reason": "goes_with", "goes_with": with_name,
                    "text": GOES_WITH_TEXT.format(dish=with_name, name=best["name"])})
    return out


def goes_with(db, branch_id, cart_ids, candidates, now_fn=now_pkt) -> dict:
    """{menu_id: {"share", "together", "with"}} from the branch's real orders; {} when switched off or data is thin."""
    if not config.PAIRINGS_ENABLED:
        return {}
    from app import pairings
    try:
        return pairings.partners(pairings.get(db, branch_id, now_fn=now_fn), cart_ids, candidates)
    except Exception:                                  # a suggestion must never break the cart
        import logging
        logging.getLogger(__name__).exception("pairings failed")
        return {}


def deal_hint(catalog, cart, now_fn=now_pkt) -> dict | None:
    """'These dishes are cheaper as a deal': the best APPROVED deal the dishes already in the cart could become, if it
    saves at least Rs 1. Only offered; the cart changes only when the customer taps "Switch" (Cart.swap_into_deal)."""
    from app import deals as deal_service
    if not cart.branch_id or sum(ln.qty for ln in cart.lines if not ln.deal) < 2:
        return None
    branch, now, best = catalog.branch(cart.branch_id), now_fn(), None
    for deal in catalog.deals():
        if deal_service.check_orderable(catalog, deal, branch, now):
            continue
        cover = cart.deal_cover(deal)
        if cover is None:
            continue
        saving = float(cover["normal"]) - float(deal["deal_price_pkr"])
        if saving >= 1 and (best is None or saving > best["saving_pkr"]):
            best = {"deal_id": deal["_id"], "name": deal["deal_name"], "price_pkr": deal_service._num(deal["deal_price_pkr"]),
                    "saving_pkr": deal_service._num(round(saving, 2)),
                    "text": f"Yeh dishes {deal['deal_name']} mein Rs {int(saving):,} sasti hain. Deal mein switch karein?"}
    return best


URDU_RE = re.compile(r"[\u0600-\u06ff]")
URDU_LABELS = {"Haan, place karo": "ہاں، آرڈر کر دیں", "Kuch change karna hai": "کچھ بدلنا ہے",
               "Points na use karein": "پوائنٹس نہ لگائیں", "Aise hi place karo": "ایسے ہی آرڈر کریں",
               "Order track karein": "آرڈر ٹریک کریں", "Menu dikhao": "مینو دکھائیں", "Menu dekhein": "مینو دیکھیں",
               "Haan, book karo": "ہاں، بک کر دیں", "Haan, add karo": "ہاں، شامل کریں", "Nahi shukriya": "نہیں، شکریہ",
               "Checkout": "چیک آؤٹ", "Deals kya hain?": "ڈیلز کیا ہیں؟", "Table book karni hai": "ٹیبل بک کرنی ہے",
               "Mera order kahan hai?": "میرا آرڈر کہاں ہے؟"}


def is_urdu(text) -> bool:
    """Written in Urdu script (at least a few Urdu letters)."""
    return len(URDU_RE.findall(str(text or ""))) >= 3


def in_urdu(replies: list) -> list:
    """The same buttons with Urdu-script labels (and the words they send). Branch and dish names stay as they are."""
    out = []
    for r in replies:
        label = URDU_LABELS.get(r.get("label"))
        if label is None:
            out.append(r)
            continue
        out.append({**r, "label": label, **({"value": label} if r.get("action") == "send" else {})})
    return out


def rewards_question(points: int, code: bool, urdu: bool = False) -> str | None:
    """Asked before an order is placed: use the points? a promo code? (docs/LOYALTY.md)"""
    if points and urdu:
        return f"🎁 آپ کے پاس پوائنٹس ہیں: اس آرڈر پر {points:,} روپے کی بچت ہو سکتی ہے۔ استعمال کریں، یا ایسے ہی آرڈر کر دوں؟"
    if points:
        return (f"🎁 Aap points se is order par Rs {points:,} bacha sakte hain. Points use karein, ya aise hi place karoon?"
                + (" Promo code hai to woh bhi likh dein." if code else ""))
    return "🏷️ Koi promo code hai? Ya aise hi place karoon?" if code else None


def quick_replies(*, branches: list, cart_summary: dict, branch_id: str | None, card: dict | None = None,
                  upsell_offer: dict | None = None, has_orders: bool = False, choices: list | None = None,
                  booking_review: bool = False, booking_talk: bool = False, points: dict | None = None) -> list:
    """The buttons for under the latest answer (at most 4). In order of priority:
    an order summary or receipt > a booking summary > the AI's own answer buttons ([[choices: ...]]) > choose a branch >
    the upsell > cart buttons > general buttons."""
    kind = (card or {}).get("kind")
    if kind == "review":
        # points: {"used", "can_use"} of a member (app/loyalty.py): one button to use them, or to keep them
        if points and points["can_use"] and not points["used"]:       # asked before placing: with the points, or without
            return [{"label": f"Points: Rs {points['can_use']} off", "action": "points", "value": "yes"},
                    {"label": "Aise hi place karo", "action": "send", "value": "Haan, aise hi place karo"},
                    {"label": "Kuch change karna hai", "action": "send", "value": "Kuch change karna hai"}]
        extra = [] if not points else [{"label": "Points na use karein", "action": "points", "value": "no"}] if points["used"] else []
        return [{"label": "Haan, place karo", "action": "send", "value": "Haan, place karo"}, *extra,
                {"label": "Kuch change karna hai", "action": "send", "value": "Kuch change karna hai"}]
    if kind == "order":
        return [{"label": "Order track karein", "action": "track", "value": card.get("order_no")},
                {"label": "Menu dikhao", "action": "menu"}]
    if booking_review:
        return [{"label": "Haan, book karo", "action": "send", "value": "Haan, book karo"},
                {"label": "Kuch change karna hai", "action": "send", "value": "Kuch change karna hai"}]
    if choices:                                   # the AI asked a question with fixed answers: tapping sends the answer
        return [{"label": c, "action": "send", "value": c} for c in choices[:4]]
    if not branch_id:
        return [{"label": b["branch_name"], "action": "branch", "value": b["_id"]} for b in branches][:4]
    if upsell_offer:
        return [{"label": "Haan, add karo", "action": "add", "value": upsell_offer["menu_id"]},
                {"label": "Nahi shukriya", "action": "dismiss"},
                {"label": "Checkout", "action": "checkout"}]
    if cart_summary.get("lines"):
        return [{"label": "Checkout", "action": "checkout"}, {"label": "Menu dekhein", "action": "menu"}]
    replies = [{"label": "Menu dikhao", "action": "menu"}, {"label": "Deals kya hain?", "action": "send",
                                                            "value": "Deals kya hain?"}]
    if config.RESERVATIONS_ENABLED and not booking_talk:      # not while a booking is already being talked about
        replies.append({"label": "Table book karni hai", "action": "send", "value": "Table book karni hai"})
    if has_orders:
        replies.append({"label": "Mera order kahan hai?", "action": "send", "value": "Mera order kahan hai?"})
    return replies[:4]
