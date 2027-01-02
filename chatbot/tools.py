"""
The tools the language model may call. Each tool:
  * reads from MongoDB (or changes the cart) and returns a small dict,
  * states the limits of the data in the result itself (unverified allergens, draft deals, unorderable dishes),
    so the model cannot "forget" them,
  * never accepts a price: prices come from the database only.

Tool SPECS (name, description, parameters) are plain JSON-schema dicts, independent of any LLM vendor.
llm.py converts them for Gemini; swapping providers later means rewriting only that adapter.
"""
import inspect
import json
import logging
import secrets
import time

from app import abuse
from app import config
from app import deals as deal_service
from app import delivery
from app import hours
from app import livechat
from app import loyalty
from app import marketing
from app import complaints
from app import orders as order_service
from app import promos
from app import reservations as booking_service
from app import table_access
from app.availability import branch_availability
from app.menu_settings import is_coming_soon
from app.search import search_documents
from . import booking_guard, cards, suggest
from .cart import Cart, CartError, pkr
from .catalog import Catalog, is_vegetarian_hint, keyword_score
from .clock import now_pkt

log = logging.getLogger(__name__)

ALLERGEN_NOTE = "Allergen information is UNVERIFIED. Never claim a dish is allergen-free; tell the customer to confirm with staff."
DIETARY_NOTE = "Dietary labels are not verified against final recipes; tell the customer to confirm with staff."

TOOL_SPECS = [
    {"name": "search_menu",
     "description": "Find dishes. Use for any question about a dish, price, category or what is available to eat. "
                    "Pass the dish name or keywords as `query` (e.g. 'chicken biryani', 'zinger', 'something sweet'); "
                    "leave `query` empty to browse using only the filters. Understands English and Roman Urdu spellings. "
                    "Returns short summaries; call get_item_details for ingredients, sizes and add-ons.",
     "parameters": {"type": "object", "properties": {
         "query": {"type": "string", "description": "Dish name or keywords, WITHOUT filler words like 'price of'"},
         "category": {"type": "string", "description": "Category name, e.g. Pakistani, BBQ, Fast Food, Pizza & Italian, "
                                                         "Chinese & Continental, Breakfast, Desserts, Beverages"},
         "dietary": {"type": "string", "enum": ["vegetarian", "non_vegetarian"], "description": "Dietary filter (unverified labels)"},
         "max_price": {"type": "number", "description": "Maximum price in PKR"},
         "only_orderable": {"type": "boolean", "description": "true = only dishes that can be added to a cart"},
         "limit": {"type": "integer", "description": "Max results, default 6, up to 15"}}}},
    {"name": "get_item_details",
     "description": "Full details of ONE dish: description, price, sizes, add-ons, recipe (ingredients per portion), "
                    "dietary and allergen information, preparation time, service hours, and which branches can order it. "
                    "Use this for recipe / ingredient / allergen / size questions.",
     "parameters": {"type": "object", "properties": {
         "menu_id": {"type": "string", "description": "The menu_id from search_menu, e.g. MENU001 (a dish name also works)"}},
         "required": ["menu_id"]}},
    {"name": "check_availability",
     "description": "Live availability of one dish right now, per branch, computed from current kitchen stock. "
                    "Use when the customer asks if something is available / in stock.",
     "parameters": {"type": "object", "properties": {
         "menu_id": {"type": "string"},
         "branch": {"type": "string", "description": "Optional branch name or id; omit to check all branches"}},
         "required": ["menu_id"]}},
    {"name": "show_menu",
     "description": "Show the customer the MENU as picture cards with prices and Add buttons (the app draws them under your "
                    "answer). Use when they ask for the menu, what you serve, the categories, or to see a whole category "
                    "('show me your BBQ'). Do NOT use it to find one particular dish (use search_menu).",
     "parameters": {"type": "object", "properties": {
         "category": {"type": "string", "description": "Optional category to open first, e.g. BBQ, Pizza, Desserts"}}}},
    {"name": "get_deals",
     "description": "List the combo / family deals: contents, choices (e.g. which drink), deal price, what the same dishes "
                    "cost separately, and whether each can be ordered now at the chosen branch (can_order). Deals marked "
                    "planned are not on offer yet.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "report_problem",
     "description": "Record a complaint about one of the customer's orders placed in this chat (or their account) so staff "
                    "follow it up. Ask what went wrong first. You cannot promise refunds, discounts or free food: a manager "
                    "decides and the customer sees the answer on the order screen.",
     "parameters": {"type": "object", "properties": {
         "order_no": {"type": "string", "description": "e.g. ORD-2026-000012"},
         "kind": {"type": "string", "enum": ["late", "wrong_item", "missing_item", "quality", "rider", "other"]},
         "details": {"type": "string", "description": "What went wrong, in the customer's words (at least a few words)"}},
         "required": ["order_no", "kind", "details"]}},
    {"name": "talk_to_staff",
     "description": "The customer wants a real person, or you cannot help after trying (a complaint you cannot solve, a "
                    "special request). Asks a staff member to take over this chat; you stay quiet until they hand it back.",
     "parameters": {"type": "object", "properties": {
         "reason": {"type": "string", "description": "One short line for the staff, e.g. 'wants to change the address of "
                                                     "UT-260101-0007'"}}}},
    {"name": "stop_offers",
     "description": "The customer asks to STOP getting offers, deals or promotional messages ('stop', 'unsubscribe', "
                    "'offers band karo', 'mujhe messages mat bhejo'). Switches offers off for their number. It can only "
                    "switch offers OFF; never use it to sign anyone up.",
     "parameters": {"type": "object", "properties": {
         "phone": {"type": "string", "description": "Only when the customer is NOT logged in: the mobile number they want "
                                                    "taken off the offers list, exactly as they typed it"}}}},
    {"name": "add_deal_to_cart",
     "description": "Add a deal (deal_id from get_deals) to the cart as one line. If the deal has choices, pass the customer's "
                    "pick for each choice, in order, as menu_ids in `choices` (ask them first). Stock is checked.",
     "parameters": {"type": "object", "properties": {
         "deal_id": {"type": "string", "description": "e.g. DEAL007"},
         "quantity": {"type": "integer", "description": "How many of the deal, default 1"},
         "choices": {"type": "array", "items": {"type": "string"},
                     "description": "One menu_id per choice of the deal, in order, e.g. ['MENU029'] for the drink"}},
         "required": ["deal_id"]}},
    {"name": "switch_to_deal",
     "description": "Replace dishes already in the cart with a deal that contains them and costs less (view_cart / the "
                    "cart result says deal_saving). Call ONLY after the customer said yes to switching.",
     "parameters": {"type": "object", "properties": {"deal_id": {"type": "string"}}, "required": ["deal_id"]}},
    {"name": "get_restaurant_info",
     "description": "Branches (addresses, opening hours, seating) and house rules: opening hours, breakfast window, pre-orders, "
                    "bank promotion, tax, minimum delivery order. Use for any question about the restaurant itself.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "set_branch",
     "description": "Choose the branch for the cart (required before adding items). While the cart has items it only "
                    "changes with move_cart=true: the dishes are then added again with that branch's prices and stock.",
     "parameters": {"type": "object", "properties": {
         "branch": {"type": "string", "description": "Branch name or id, e.g. 'PECHS' or 'Gulshan-e-Iqbal'"},
         "move_cart": {"type": "boolean", "description": "true ONLY after the customer agreed to move their cart to this "
                                                        "branch (e.g. it is the branch that delivers to their area)"}},
         "required": ["branch"]}},
    {"name": "check_delivery",
     "description": "Delivery to an area: is it delivered, from which branch, the fee for the current cart, the minimum "
                    "order, the order total for free delivery, and the time. Without `area`: the list of areas. When the "
                    "cart has no branch yet (or is empty), the branch that delivers there is chosen automatically.",
     "parameters": {"type": "object", "properties": {
         "area": {"type": "string", "description": "The area / neighbourhood the customer gave, e.g. 'Gulshan block 13', "
                                                   "'DHA', 'NIPA'"}}}},
    {"name": "add_to_cart",
     "description": "Add a dish to the cart. Checks that it can be ordered and that live stock covers the WHOLE cart. "
                    "Prices come from the database; you cannot set them. Use menu_id / variant_id / addon_ids exactly as "
                    "returned by get_item_details. Omit variant_id if the dish has only one orderable size.",
     "parameters": {"type": "object", "properties": {
         "menu_id": {"type": "string"},
         "quantity": {"type": "integer", "description": "Whole number 1-20, default 1"},
         "variant_id": {"type": "string", "description": "Size id, only when the dish has several orderable sizes"},
         "addon_ids": {"type": "array", "items": {"type": "string"}, "description": "Add-on ids the customer asked for"},
         "notes": {"type": "string", "description": "Special instructions, e.g. 'less spicy'"}},
         "required": ["menu_id"]}},
    {"name": "remove_from_cart",
     "description": "Remove a cart line, or reduce its quantity. Use the line_id shown by view_cart / add_to_cart (e.g. L1).",
     "parameters": {"type": "object", "properties": {
         "line_id": {"type": "string"},
         "quantity": {"type": "integer", "description": "How many to remove; omit to remove the whole line"}},
         "required": ["line_id"]}},
    {"name": "view_cart",
     "description": "Show the current cart with line totals and the subtotal.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "clear_cart",
     "description": "Empty the cart (the chosen branch is kept).",
     "parameters": {"type": "object", "properties": {}}},
]

# Real orders. Two steps on purpose: review_order shows the customer exactly what will be sent; place_order sends it, and the
# code refuses unless the customer has replied since the review (see ToolBox.tool_place_order).
ORDER_TOOL_SPECS = [
    {"name": "review_order",
     "description": "Step 1 of placing a REAL order from the current cart. Checks every detail (items, prices, live stock, "
                    "customer details) and returns the summary to show the customer. Nothing is sent to the restaurant. "
                    "First collect, one question at a time: order_type, the customer's name, a mobile number (pickup and "
                    "delivery), the full address (delivery) or the table number and table PIN (dine_in), then the extras described "
                    "below (landmark and rider instructions for delivery, pickup time for pickup, how they will pay).",
     "parameters": {"type": "object", "properties": {
         "order_type": {"type": "string", "enum": ["pickup", "dine_in", "delivery"]},
         "customer_name": {"type": "string"},
         "phone": {"type": "string", "description": "Pakistani mobile number, e.g. 0300 1234567 (pickup and delivery)"},
         "address": {"type": "string", "description": "Full delivery address: house/flat, street, block, area (delivery only)"},
         "area": {"type": "string", "description": "Delivery: the area as check_delivery returned it, e.g. 'Gulshan-e-Iqbal'"},
         "table_no": {"type": "integer", "description": "Table number (dine_in only; leave out if the guest scanned the QR code)"},
         "table_pin": {"type": "string", "description": "dine_in: the 4-digit PIN of the table, from the waiter (once per visit)"},
         "note": {"type": "string", "description": "A note for the KITCHEN about the whole order, e.g. 'less spicy'"},
         "landmark": {"type": "string", "description": "Delivery: a nearby landmark, e.g. 'near Agha's Supermarket' "
                                                       "(optional: leave out if the customer has none)"},
         "delivery_instructions": {"type": "string", "description": "Delivery: instructions for the RIDER, e.g. 'ring "
                                                                    "the bell twice', 'call at the gate' (optional)"},
         "pickup_time": {"type": "string", "description": "Pickup: 'asap' or a time later today such as '19:30'"},
         "payment": {"type": "string", "enum": ["cash", "card", "online"],
                     "description": "How the customer will pay (pickup and delivery). Offer only the ways in the "
                                    "ordering rules. Default: cash"},
         "use_points": {"type": "boolean", "description": "true when the customer asked to pay part of this order with their "
                                                          "loyalty points. Leave it out otherwise"},
         "promo_code": {"type": "string", "description": "A promo code the customer typed themselves, such as EID10. Never invent, guess or "
                                                         "suggest a code; you do not know which codes exist"}},
         "required": ["order_type", "customer_name"]}},
    {"name": "place_order",
     "description": "Step 2: send the order checked by review_order to the restaurant. Call it ONLY after the customer has "
                    "seen the review summary and clearly said yes in a NEW message. Never call it in the same reply as "
                    "review_order. Returns the order number.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "my_orders",
     "description": "Live status of the orders placed in this chat (e.g. 'where is my order?', 'is it ready?').",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "my_points",
     "description": "The customer's loyalty points: balance, orders until the next bonus, and the rules ('mere kitne points "
                    "hain?'). Only for a logged-in or WhatsApp customer.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "cancel_order",
     "description": "Cancel an order placed in this chat. Only possible while it is still waiting for the restaurant to "
                    "accept it. Confirm with the customer first.",
     "parameters": {"type": "object", "properties": {
         "order_no": {"type": "string", "description": "e.g. ORD-2026-000012"}},
         "required": ["order_no"]}},
]
ORDER_TOOL_NAMES = {s["name"] for s in ORDER_TOOL_SPECS}

# Table bookings: the same two-step pattern as orders (review_booking shows it; confirm_booking makes it after a "yes").
_WHEN = {
    "branch": {"type": "string", "description": "PECHS or Gulshan-e-Iqbal"},
    "date": {"type": "string", "description": "YYYY-MM-DD, worked out from the current local time"},
    "time": {"type": "string", "description": "24-hour HH:MM, e.g. 19:30"},
    "party_size": {"type": "integer", "description": "number of guests"}}
_STAY = {"stay_minutes": {"type": "integer", "description": "ONLY if the guest asked for a length: 60, 90 or 120. "
                                                            "Leave it out for the usual length for their group size."}}
BOOKING_TOOL_SPECS = [
    {"name": "check_tables",
     "description": "Is a table free for this many guests at this date and time? If not, returns nearby free times. "
                    "Nothing is booked.",
     "parameters": {"type": "object", "properties": {**_WHEN, **_STAY}, "required": list(_WHEN)}},
    {"name": "review_booking",
     "description": "Step 1 of booking a table: checks everything (time, party size, free table, guest details) and returns "
                    "the summary to show the guest. Nothing is booked. Needs the guest's name and mobile number "
                    "(filled in automatically when the guest is logged in).",
     "parameters": {"type": "object", "properties": {
         **_WHEN, **_STAY, "guest_name": {"type": "string"},
         "phone": {"type": "string", "description": "Pakistani mobile number, e.g. 0300 1234567"},
         "note": {"type": "string", "description": "e.g. 'birthday', 'high chair needed'"}},
         "required": list(_WHEN)}},
    {"name": "confirm_booking",
     "description": "Step 2: make the booking reviewed with review_booking. Call it ONLY after the guest has seen the summary "
                    "and clearly said yes in a NEW message. Never in the same reply as review_booking.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "my_bookings",
     "description": "The table bookings made in this chat, with their live status.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "cancel_booking",
     "description": "Cancel a table booking made in this chat (only while it is still upcoming). Confirm with the guest first.",
     "parameters": {"type": "object", "properties": {
         "reservation_no": {"type": "string", "description": "e.g. RES-2026-000004"}},
         "required": ["reservation_no"]}},
]
BOOKING_TOOL_NAMES = {s["name"] for s in BOOKING_TOOL_SPECS}


class ToolBox:
    def __init__(self, db, embedder_factory=None, now_fn=now_pkt, catalog: Catalog | None = None,
                 session_id: str | None = None):
        self.db = db
        self.catalog = catalog or Catalog(db)
        self.cart = Cart(self.catalog, now_fn)
        self._embedder_factory = embedder_factory
        self.now_fn = now_fn
        self._semantic_off_until = 0.0          # circuit breaker: after a failure, skip embeddings for a while
        self.session_id = session_id            # the chat this toolbox belongs to (set by the app)
        self.turn = 0                           # customer messages so far; the agent adds 1 per message
        self.review: dict | None = None         # the last order summary shown to the customer
        self.orders: list = []                  # order numbers placed in this chat
        self.booking_review: dict | None = None # the last booking summary shown to the guest
        self.bookings: list = []                # reservation numbers made in this chat
        self.account: dict | None = None        # the customer app account logged in right now (app/customers.py), if any
        self.table: dict | None = None          # the table the guest sits at: branch_id, table_no, visit (app/table_access.py)
        self.guest_said: str | None = None      # the guest's recent messages (set by the agent): bookings use only what
                                                # the guest really said (chatbot/booking_guard.py). None = not checked

    # ------------------------------------------------------------------ dispatch
    def specs(self) -> list:
        return (TOOL_SPECS + (ORDER_TOOL_SPECS if config.ORDERS_ENABLED else [])
                + (BOOKING_TOOL_SPECS if config.RESERVATIONS_ENABLED else []))

    def call(self, name: str, args: dict | None = None) -> dict:
        """Run one tool. Never raises: problems come back as {"error": ...} so the model can recover."""
        fn = getattr(self, f"tool_{name}", None)
        if (name in ORDER_TOOL_NAMES and not config.ORDERS_ENABLED) or \
                (name in BOOKING_TOOL_NAMES and not config.RESERVATIONS_ENABLED):
            fn = None
        if fn is None:
            return {"error": f"Unknown tool '{name}'. Available: {', '.join(s['name'] for s in self.specs())}"}
        try:
            inspect.signature(fn).bind(**(args or {}))            # catches wrong / unexpected / missing arguments
        except TypeError as exc:
            return {"error": f"Invalid arguments for {name}: {exc}"}
        try:
            return fn(**(args or {}))
        except (delivery.DeliveryError, hours.HoursError, livechat.LiveChatError, complaints.ComplaintError,
                table_access.TableError) as exc:
            return {"error": str(exc)}
        except booking_service.ReservationError as exc:
            return {"error": str(exc), **({"free_times": exc.alternatives} if exc.alternatives else {})}
        except (CartError, order_service.OrderError) as exc:
            return {"error": str(exc)}
        except Exception as exc:                       # database down, bug, ...
            log.exception("tool %s failed", name)
            return {"error": f"The {name} tool failed ({type(exc).__name__}). Apologise and suggest trying again."}

    # ------------------------------------------------------------------ helpers
    def _orderable_at(self, item: dict) -> list:
        return [b.get("branch_name", b["branch_id"]) for b in item.get("branches", []) if b.get("enabled_for_order") == "Yes"]

    def _summary(self, item: dict, match: str | None = None) -> dict:
        out = {"menu_id": item["menu_id"], "name": item["item_name"], "category": item.get("category"),
               "price_pkr": pkr(item["base_price_pkr"]) if item.get("base_price_pkr") is not None else None,
               "dietary": item.get("dietary_hint"), "orderable_at": self._orderable_at(item)}
        if match:
            out["match"] = match
        return out

    def _resolve_item(self, ref: str) -> dict:
        item = self.catalog.get(ref) or self.catalog.best_by_name(ref)
        if item is not None and self._hidden(item):
            item = None                                          # staff hid the coming-soon dishes: not on the menu
        if item is None:
            raise CartError(f"Dish '{ref}' was not found. Use search_menu to find the right dish.")
        return item

    def _hidden(self, item: dict) -> bool:
        return is_coming_soon(item) and not self.catalog.show_coming_soon()

    def _resolve_branch(self, ref: str | None) -> list:
        if not ref:
            return self.catalog.branches()
        ref_l = ref.strip().lower()
        found = [b for b in self.catalog.branches() if ref_l in (b["_id"].lower(), b["branch_name"].lower())
                 or ref_l in b["branch_name"].lower()]
        if not found:
            raise CartError(f"Unknown branch '{ref}'. Branches: {', '.join(b['branch_name'] for b in self.catalog.branches())}")
        return found

    # ------------------------------------------------------------------ read tools
    def tool_search_menu(self, query: str | None = None, category: str | None = None, dietary: str | None = None,
                         max_price=None, only_orderable: bool = False, limit=6) -> dict:
        limit = max(1, min(int(limit or 6), 15))
        items = [i for i in self.catalog.items() if not self._hidden(i)]
        by_id = {i["menu_id"]: i for i in items}
        notes: list = []
        ranked: list = []                     # (menu_id, match description)

        if query and query.strip():
            kw = sorted(((keyword_score(query, i), i["menu_id"]) for i in items), reverse=True)
            strong = [(mid, "name/alias match") for s, mid in kw if s >= 0.85]
            weak = [(mid, "partial match") for s, mid in kw if 0.55 <= s < 0.85]
            semantic: list = []
            exact_name_found = bool(kw) and kw[0][0] >= 0.9          # "chicken biryani" needs no embedding call
            if not exact_name_found and time.monotonic() >= self._semantic_off_until:
                try:
                    embedder = self._embedder_factory() if self._embedder_factory else None
                    if embedder is not None:
                        hits, _engine = search_documents(self.db, embedder, query, k=limit * 2, doc_type="menu_item")
                        semantic = [(h["metadata"]["menu_id"], "similar in meaning") for h in hits if h["score"] >= 0.5]
                except Exception as exc:
                    log.warning("semantic search unavailable: %s", exc)
                    self._semantic_off_until = time.monotonic() + 120      # do not make every question wait again
                    notes.append("Meaning-based search was unavailable; only name matching was used.")
            seen: set = set()
            for mid, why in strong + semantic + weak:
                if mid not in seen and mid in by_id:
                    seen.add(mid)
                    ranked.append((mid, why))
        else:
            ranked = [(i["menu_id"], None) for i in items]

        results = []
        cat_l = category.strip().lower() if category else None
        for mid, why in ranked:
            item = by_id[mid]
            if cat_l and cat_l not in (item.get("category") or "").lower() and cat_l != (item.get("category_id") or "").lower():
                continue
            if dietary:
                veg = is_vegetarian_hint(item.get("dietary_hint"))
                if (dietary == "vegetarian" and veg is not True) or (dietary == "non_vegetarian" and veg is not False):
                    continue
            if max_price is not None and (item.get("base_price_pkr") is None or item["base_price_pkr"] > float(max_price)):
                continue
            if only_orderable and not self._orderable_at(item):
                continue
            results.append(self._summary(item, why))
            if len(results) >= limit:
                break

        out = {"count": len(results), "results": results}
        if dietary:
            notes.append(DIETARY_NOTE)
        if not results:
            notes.append("No matching dishes. Say so honestly; do not invent dishes. You may suggest browsing a category.")
        if results and all(not r["orderable_at"] for r in results):
            notes.append("None of these can be ordered yet; they can only be described.")
        if notes:
            out["notes"] = notes
        return out

    def tool_get_item_details(self, menu_id: str) -> dict:
        item = self._resolve_item(menu_id)
        orderable = self._orderable_at(item)
        verified = item.get("allergen_verified") == "Verified"
        return {
            "menu_id": item["menu_id"], "name": item["item_name"], "category": item.get("category"),
            "description": item.get("description"),
            "price_pkr": pkr(item["base_price_pkr"]) if item.get("base_price_pkr") is not None else None,
            "prep_time_minutes": item.get("prep_time_min"), "service_window": item.get("service_window"),
            "sizes": [{"variant_id": v["variant_id"], "name": v.get("variant_name"),
                       "price_pkr": pkr(v["price_pkr"]) if v.get("price_pkr") is not None else None,
                       "orderable": v.get("approved_for_orders") == "Yes"} for v in item.get("variants", [])],
            "add_ons": [{"addon_id": a["addon_id"], "name": a.get("addon_name"),
                         "price_pkr": pkr(a["price_pkr"]) if a.get("price_pkr") is not None else None,
                         "selectable": a.get("selectable") == "Yes", "status": a.get("order_status")}
                        for a in item.get("addons", [])],
            "recipe_per_portion": [{"ingredient": r.get("ingredient_name") or r["ingredient_id"],
                                    "quantity": r["qty_per_portion"], "unit": r.get("unit")} for r in item.get("recipe", [])],
            "recipe_note": None if item.get("recipe") else "The recipe for this dish has not been documented yet.",
            "dietary": item.get("dietary_hint"), "dietary_note": DIETARY_NOTE,
            "allergens_listed": item.get("allergen_hint"),
            "allergen_note": None if verified else ALLERGEN_NOTE,
            "also_known_as": [a["customer_phrase"] for a in item.get("aliases", [])],
            "orderable_at": orderable,
            "ordering_note": None if orderable else "This dish is on the menu but cannot be ordered yet (still being set up).",
        }

    def tool_check_availability(self, menu_id: str, branch: str | None = None) -> dict:
        item = self._resolve_item(menu_id)
        rows = []
        for b in self._resolve_branch(branch):
            found = branch_availability(self.db, b["_id"], item["_id"])
            if not found:
                rows.append({"branch": b["branch_name"], "status": "NOT_OFFERED"})
                continue
            r = found[0]
            status = r["availability"]
            row = {"branch": b["branch_name"], "status": status}
            if status in ("AVAILABLE", "LOW"):
                row["portions_available_now"] = r["live_max_portions"]
            if status == "DISABLED":
                row["message"] = "On the menu but not orderable yet at this branch (still being set up)."
            elif status == "PAUSED":
                row["message"] = "Not available right now at this branch."
            elif status == "OUT_OF_STOCK":
                row["message"] = "Out of stock right now."
            rows.append(row)
        return {"dish": item["item_name"], "menu_id": item["menu_id"], "branches": rows,
                "note": "Live figures change as stock is used; the cart re-checks stock when items are added."}

    def tool_get_deals(self) -> dict:
        branch = self.catalog.branch(self.cart.branch_id) if self.cart.branch_id else None
        offers = deal_service.list_for_branch(self.db, self.catalog, branch, self.now_fn(), include_drafts=True)
        deals = []
        for v in offers:
            entry = {"deal_id": v["deal_id"], "name": v["name"], "includes": v["includes"], "deal_price_pkr": v["price_pkr"],
                     "items_priced_separately_pkr": v["normal_price_pkr"], "saving_pkr": v["saving_pkr"],
                     "can_order": v["can_order"]}
            if v["choices"]:
                entry["choices"] = [{"choose": f"{c['qty']} x {c['label']}",
                                     "options": [f"{o['name']} ({o['menu_id']})" for o in c["options"]]} for c in v["choices"]]
            if v["when"]:
                entry["when"] = v["when"]
            if v["status"] == deal_service.DRAFT:
                entry["can_order"] = False
                entry["status"] = "planned deal, not on offer yet"
            elif not v["can_order"]:
                entry["why_not"] = v["note"]
            deals.append(entry)
        out = {"deals": deals}
        if not branch:
            out["note"] = "No branch chosen: whether a deal can be ordered depends on the branch. Ask which branch."
        if not any(d["can_order"] for d in deals):
            out["important"] = ("No deal can be ordered right now. Present planned deals as planned (not confirmed) and "
                                "do not add them to the cart.")
        return out

    def tool_report_problem(self, order_no: str, kind: str, details: str) -> dict:
        number = str(order_no or "").strip().upper()
        from app import customers
        own = list(self.orders)
        if self.account and customers.owns_order(self.db, self.account["_id"], number):
            own.append(number)
        if number not in own:
            return {"error": "That order was not placed from this chat or the customer's account. Ask for the right order "
                             "number, or offer talk_to_staff."}
        c = complaints.create(self.db, order=order_service.get_order(self.db, number), kind=kind, text=details,
                              source="chat", now_fn=self.now_fn)
        return {"complaint_no": c["complaint_no"], "status": "received",
                "tell_the_customer": "Sorry for the trouble. The complaint is recorded and staff will look into it; the "
                                     "answer appears on the order's tracking screen. Do NOT promise any refund, discount "
                                     "or free food."}

    def tool_talk_to_staff(self, reason: str | None = None) -> dict:
        if not self.session_id or not config.LIVE_CHAT_ENABLED or \
                self.db["chat_sessions"].find_one({"_id": self.session_id}, {"_id": 1}) is None:
            phone = config.RESTAURANT_PHONE or "the restaurant"
            return {"error": f"Talking to staff is not available in this chat. Give the customer the number: {phone}."}
        acc = self.account or {}
        branch = self.catalog.branch(self.cart.branch_id) if self.cart.branch_id else None
        live = livechat.request(self.db, self.session_id, branch=branch, reason=reason, now_fn=self.now_fn,
                                customer={"name": acc.get("name"),
                                          "phone_masked": order_service.mask_phone(acc["_id"]) if acc else None})
        return {"asked": True, "state": live["state"],
                "tell_the_customer": "A staff member has been asked to join this chat and will reply here soon "
                                     f"(usually within {config.LIVE_CHAT_WAIT_MINUTES:g} minutes). Say this in one short "
                                     "line and nothing else."}

    def tool_stop_offers(self, phone: str | None = None) -> dict:
        """Offers off (docs/MARKETING.md). The answer never says whether the number was on the list."""
        number = self.account["_id"] if self.account else order_service.normalize_phone(phone)
        if not number:
            return {"error": "Ask the customer for the mobile number to take off the offers list (or to log in)."}
        marketing.opt_out(self.db, number, source="chat", now_fn=self.now_fn)
        return {"done": True,
                "tell_the_customer": f"Offers are switched off for {order_service.mask_phone(number)}. They will not get "
                                     "offers or deal messages from us any more; order updates still come. They can switch "
                                     "offers on again in Account. Say this in one or two short lines."}

    def tool_add_deal_to_cart(self, deal_id: str, quantity=1, choices=None) -> dict:
        line, warnings = self.cart.add_deal(deal_id, quantity, choices)
        out = {"added": f"{line.qty} x {line.item_name}", "includes": [f"{p['qty']} x {p['item_name']}"
                                                                     for p in line.deal["parts"]],
               "cart": self.cart.summary()}
        if warnings:
            out["warnings"] = warnings
        return out

    def tool_switch_to_deal(self, deal_id: str) -> dict:
        line, saving = self.cart.swap_into_deal(deal_id)
        return {"switched": f"Those dishes are now 1 x {line.item_name}", "saving_pkr": pkr(saving),
                "cart": self.cart.summary()}

    def tool_show_menu(self, category: str | None = None) -> dict:
        sections = cards.menu_sections(self.catalog, self.db, self.cart.branch_id)
        chosen = cards.find_category(sections, category)
        if category and chosen is None:
            return {"error": f"There is no '{category}' category.",
                    "categories": [s["category"] for s in sections]}
        out = {"shown": True, "branch": self.cart.branch_name, "category": chosen, "categories": cards.menu_overview(sections),
               "note": "The menu is now shown under your answer as picture cards with prices. Reply in one or two "
                       "sentences (do not list the dishes): say they can tap a category and press Add, or tell you what "
                       "they like."}
        if not self.cart.branch_id:
            out["branch_note"] = ("No branch chosen yet: prices shown are the standard prices and Add buttons are off. "
                                  "Ask which branch they want.")
        return out

    def _hours(self, b: dict) -> dict:
        return hours.public(self.db, b, now_fn=self.now_fn)

    def tool_get_restaurant_info(self) -> dict:
        branches = []
        for b in self.catalog.branches():
            h = self._hours(b)
            branches.append({"id": b["_id"], "name": b["branch_name"], "address": b.get("address_demo"),
                             "hours": h["hours_text"], "open_now": h["accepting"], "right_now": h["status_text"],
                             "seats": b.get("seats"), "status": b.get("status")})
        return {
            "branches": branches,
            "rules": [{"topic": r["rule_name"], "value": r.get("value"), "verification": r.get("verification_status"),
                       "comment": r.get("comment")} for r in self.catalog.rules()],
            "note": "Where a rule says 'Pending', 'Not configured' or 'Demo assumption' it is NOT confirmed; say so. "
                    "Addresses are demo addresses. Opening hours: use each branch's hours and right_now (they are live; "
                    "the 'Operating hours' rule is only the original plan).",
        }

    # ------------------------------------------------------------------ cart tools
    def tool_set_branch(self, branch: str, move_cart: bool = False) -> dict:
        if move_cart and self.cart.lines:
            b, notices = self.cart.move_to_branch(branch)
            out = {"branch": b["branch_name"], "message": f"Cart moved to {b['branch_name']} with its prices and stock.",
                   "cart": self.cart.summary()}
            if notices:
                out["could_not_move"] = notices
            return self._with_hours(out, b)
        b = self.cart.set_branch(branch)
        out = {"branch": b["branch_name"], "message": f"Branch set to {b['branch_name']}."}
        return self._with_hours(out, b)

    def _with_hours(self, out: dict, b: dict) -> dict:
        h = self._hours(b)
        out["hours"] = h["status_text"]
        if not h["accepting"]:
            others = [x["branch_name"] for x in self.catalog.branches()
                      if x["_id"] != b["_id"] and self._hours(x)["accepting"]]
            out["note"] = (f"{b['branch_name']} is not taking orders right now ({h['status_text']}). Tell the customer"
                           + (f"; {', '.join(others)} is open" if others else "") + ".")
        return out

    def tool_check_delivery(self, area: str | None = None) -> dict:
        if not delivery.has_zones(self.db):
            return {"areas": "not set up", "message": "Delivery areas are not set up: the restaurant confirms the delivery "
                                                      "charge by phone. Any address can be given."}
        if not area or not area.strip():
            by_branch: dict = {}
            for z in delivery.list_zones(self.db, active_only=True):
                by_branch.setdefault(z["branch_name"], []).append(
                    f"{z['area']} (PKR {z['fee_pkr']}, about {z['eta_minutes']} min)")
            return {"areas_by_branch": by_branch, "note": "Fees are per order. Ask which area the customer is in."}
        subtotal = self.cart.subtotal() if self.cart.lines else None
        q = delivery.quote(self.db, area=area, branch_id=self.cart.branch_id, subtotal=subtotal)
        out = {"area": q["area"], "delivered_from": q["branch_name"], "delivery_fee_pkr": q["usual_fee_pkr"],
               "minimum_order_pkr": q["min_order_pkr"], "free_delivery_from_pkr": q["free_above_pkr"],
               "delivery_minutes": q["eta_minutes"], "use_in_review_order": {"area": q["area"]}}
        if subtotal is not None:
            out["fee_for_this_cart_pkr"] = q["fee_pkr"]
            if q["short_for_min_pkr"]:
                out["below_minimum_by_pkr"] = q["short_for_min_pkr"]
            if q["short_for_free_pkr"]:
                out["more_for_free_delivery_pkr"] = q["short_for_free_pkr"]
        if q["branch_id"] != self.cart.branch_id:
            if not self.cart.lines:
                self.cart.set_branch(q["branch_id"])
                out["branch"] = f"Branch set to {q['branch_name']}, the branch that delivers to {q['area']}."
            else:
                out["branch_switch_needed"] = (
                    f"The cart is from {self.cart.branch_name}, but {q['area']} is delivered from {q['branch_name']}. "
                    f"Ask the customer whether to move the cart to {q['branch_name']} (then call set_branch with "
                    "move_cart=true), or to choose pickup instead.")
        return out

    def tool_add_to_cart(self, menu_id: str, quantity=1, variant_id: str | None = None, addon_ids=None,
                         notes: str | None = None) -> dict:
        item = self._resolve_item(menu_id)
        line, warnings = self.cart.add_item(item["menu_id"], quantity, variant_id, addon_ids, notes)
        out = {"added": f"{line.qty} x {line.item_name}", "menu_id": item["menu_id"], "name": item["item_name"],
               "cart": self.cart.summary()}
        hint = suggest.deal_hint(self.catalog, self.cart, now_fn=self.now_fn)
        if hint:
            out["deal_saving"] = (f"{hint['name']} ({hint['deal_id']}) has these dishes for PKR {hint['price_pkr']:,}, "
                                  f"PKR {hint['saving_pkr']:,} less. You may offer to switch (switch_to_deal) - only "
                                  "after a yes.")
        if warnings:
            out["warnings"] = warnings
        return out

    def tool_remove_from_cart(self, line_id: str, quantity=None) -> dict:
        message = self.cart.remove(line_id, quantity)
        return {"message": message, "cart": self.cart.summary()}

    def tool_view_cart(self) -> dict:
        return self.cart.summary() if self.cart.lines else {
            "cart": "empty", "branch": self.cart.branch_name,
            "order_status": "NOT PLACED - this is only a preview; no order has been sent to the restaurant"}

    def tool_clear_cart(self) -> dict:
        self.cart.clear()
        return {"message": "Cart cleared.", "branch": self.cart.branch_name}

    # ------------------------------------------------------------------ real orders (two steps)
    def _cart_fingerprint(self) -> str:
        return json.dumps(self.cart.to_state(), sort_keys=True)

    def _at_table(self, table_no, pin) -> dict:
        """Which table, and the proof that the guest sits there. The PIN is needed once per visit."""
        here = self.table if self.table and self.table["branch_id"] == self.cart.branch_id else None
        no = table_no if table_no not in (None, "") else (here or {}).get("table_no")
        try:
            no = int(no)
        except (TypeError, ValueError):
            return {"table_no": no}                  # prepare_order asks for the table number
        if pin and self.cart.branch_id:
            access = table_access.check_pin(self.db, self.cart.branch_id, no, pin, self.now_fn)
            here = self.table = {"branch_id": access["branch_id"], "table_no": no, "visit": access["visit"]}
        return {"table_no": no, "table_visit": here.get("visit") if here and here["table_no"] == no else None}

    def tool_review_order(self, order_type: str, customer_name: str | None = None, phone: str | None = None, address: str | None = None,
                          table_no=None, note: str | None = None, landmark: str | None = None,
                          delivery_instructions: str | None = None, pickup_time: str | None = None,
                          payment: str | None = None, area: str | None = None, use_points: bool = False,
                          table_pin: str | None = None, promo_code: str | None = None) -> dict:
        if not self.cart.lines:
            return {"error": "The cart is empty. Add dishes before reviewing an order."}
        if self.account:                           # logged in to the app: their saved name and number unless they give others
            customer_name = customer_name or self.account.get("name")
            phone = phone or self.account["_id"]
        details = {"branch": self.cart.branch_id, "order_type": order_type, "customer_name": customer_name, "phone": phone,
                   "address": address, "table_no": table_no, "note": note, "landmark": landmark,
                   "delivery_instructions": delivery_instructions, "pickup_time": pickup_time, "payment": payment,
                   "area": area, "promo_code": promo_code or None}
        if order_type == "dine_in":
            details.update(self._at_table(table_no, table_pin))
        member = self.account["_id"] if self.account else None
        draft = order_service.prepare_order(self.db, items=self.cart.to_state()["lines"], now_fn=self.now_fn,
                                            for_customer=True, account=member, points=bool(use_points and member), **details)
        draft.pop("_needs", None)
        used = (draft.get("points") or {}).get("used", 0)
        if used:                                   # place_order uses exactly what this summary showed
            details["points"] = used
        at_table = order_type == "dine_in"         # guests who gave the table PIN may order as often as they like
        try:                                       # limits per phone and per chat: tell the customer now, not after "yes"
            if not at_table:
                abuse.check_new_order(self.db, phone=draft["customer"]["phone"], session_id=self.session_id,
                                      now_fn=self.now_fn)
        except abuse.LimitReached as exc:
            return {"error": f"{exc} Tell the customer this politely; do not try to place the order."}
        call = [] if at_table else abuse.call_reasons(self.db, phone=draft["customer"]["phone"], total_pkr=draft["total_pkr"],
                                                      now_fn=self.now_fn)
        self.review = {"token": secrets.token_urlsafe(12), "turn": self.turn, "cart": self._cart_fingerprint(),
                       "details": details}
        summary = {"order_type": order_service.ORDER_TYPE_LABELS[order_type], "branch": draft["branch_name"],
                   "name": draft["customer"]["name"], "phone": order_service.mask_phone(draft["customer"]["phone"]),
                   "items": [f"{ln['qty']} x {ln['item_name']}{order_service.size_suffix(ln['size'])}"
                             f"{order_service.deal_contents(ln)} = PKR {ln['line_total_pkr']}"
                             + (f", add-ons: {', '.join(a['name'] for a in ln['add_ons'])}" if ln["add_ons"] else "")
                             + (f", note: {ln['notes']}" if ln["notes"] else "") for ln in draft["lines"]],
                   "subtotal_pkr": draft["subtotal_pkr"], "total_pkr": draft["total_pkr"],
                   "payment": draft["payment"]["method"], "charges_note": draft["charges_note"]}
        for key in ("delivery_fee_pkr", "table_no", "note", "estimated_minutes", "delivery_minutes"):
            if draft.get(key) is not None:
                summary[key] = draft[key]
        if draft.get("promo"):
            summary["promo"] = {"code": draft["promo"]["code"], "discount_pkr": draft["promo"]["amount"]}
        if member and loyalty.is_on(self.db):
            summary["points"] = {"balance": loyalty.balance(self.db, member), "used": used,
                                 "can_use": loyalty.usable(self.db, member, draft["subtotal_pkr"]),
                                 "will_earn": loyalty.points_for(draft["subtotal_pkr"] - used - (draft.get("promo") or {}).get("amount", 0))}
        if draft.get("delivery"):
            summary["delivery_address"] = draft["delivery"]["address"]
            if draft["delivery"].get("area"):
                summary["delivery_area"] = draft["delivery"]["area"]
                if draft.get("delivery_fee_pkr") == 0:
                    summary["delivery_fee"] = "free"
            summary["landmark"] = draft["delivery"].get("landmark") or "none"
            summary["rider_instructions"] = draft["delivery"].get("instructions") or "none"
        if order_type == "pickup":
            summary["pickup_time"] = draft["pickup_at"][11:16] if draft.get("pickup_at") else "as soon as it is ready"
        if draft["payment"].get("choice") == "online":
            summary["transfer"] = ("After the order is placed, the customer sends the money to "
                                   + (config.PAYMENT_ONLINE_DETAILS or "the account the restaurant gives when they call")
                                   + "; the food leaves only once the restaurant sees the transfer.")
        if draft["warnings"]:
            summary["warnings"] = draft["warnings"]
        if call:
            summary["phone_check"] = "After the order is placed, the restaurant will call this number to confirm it before cooking."
        points = (summary.get("points") or {}).get("can_use", 0) if not used else 0
        code = not draft.get("promo") and promos.any_now(self.db, branch_id=draft["branch_id"], order_type=order_type, now=self.now_fn())
        ask = suggest.rewards_question(points, code)         # the agent adds it when the model forgets (agent.chat)
        if ask:
            summary["ask_before_placing"] = ask
        return {"review": summary, "status": "NOT SENT YET",
                "next_step": (("Show this summary, and you MUST ask ask_before_placing in the customer's language, together with "
                               "whether to place the order. ") if ask else "") + "Show this summary to the customer and ask them to confirm. Call place_order only after they "
                             "say yes in their next message. If they want changes, change the cart or details and review again."}

    def tool_place_order(self) -> dict:
        review = self.review
        if review is None:
            return {"error": "There is no reviewed order. Collect the details, call review_order and show the summary first."}
        if self.turn <= review["turn"]:
            return {"error": "The customer has not confirmed yet. Show the review summary and wait for their reply; call "
                             "place_order only after they confirm in their next message."}
        if self._cart_fingerprint() != review["cart"]:
            self.review = None
            return {"error": "The cart changed after the review. Call review_order again and show the new summary."}
        account = self.account["_id"] if self.account else None
        order = order_service.create_order(
            self.db, source="chat", session_id=self.session_id, client_key=f"chat:{review['token']}", by="customer (chat)",
            items=self.cart.to_state()["lines"], account=account, now_fn=self.now_fn, **review["details"])
        if account and order.get("delivery") and not self.account.get("guest"):   # accounts remember addresses (newest first)
            try:
                from app import customers
                customers.remember_address(self.db, account, address=order["delivery"]["address"],
                                           landmark=order["delivery"].get("landmark"),
                                           instructions=order["delivery"].get("instructions"),
                                           area=order["delivery"].get("area"), now_fn=self.now_fn)
            except Exception:                         # a convenience: never fail the order for it
                log.exception("could not save the delivery address")
        if order["order_no"] not in self.orders:
            self.orders.append(order["order_no"])
        self.review = None
        self.cart.clear()
        self.catalog.invalidate()                     # stock just changed; do not answer from a stale cache
        accepted = order["status"] == order_service.CONFIRMED
        return {"placed": True, "order": order_service.customer_view(order),
                "message": ("Order placed and accepted by the restaurant." if accepted else
                            "Order placed. It is waiting for the restaurant to accept it; the status will update here.")
                           + " Give the customer the order number."}

    def tool_my_orders(self) -> dict:
        if not self.orders:
            return {"orders": [], "message": "No orders have been placed in this chat."}
        found = order_service.list_orders(self.db, order_nos=self.orders)
        return {"orders": [order_service.customer_view(o) for o in found]}

    def tool_my_points(self) -> dict:
        if not self.account:
            return {"error": "Points belong to an account. The customer can log in (or make an account) in the app first."}
        if not loyalty.is_on(self.db):
            return {"error": "Loyalty points are not available right now."}
        view = loyalty.customer_view(self.db, self.account["_id"])
        return {k: v for k, v in view.items() if k != "history"}

    def tool_cancel_order(self, order_no: str) -> dict:
        order = order_service.cancel_by_customer(self.db, order_no, self.orders, now_fn=self.now_fn)
        self.catalog.invalidate()
        return {"cancelled": True, "order": order_service.customer_view(order)}

    # ------------------------------------------------------------------ table bookings (two steps)
    def _unsaid(self, **details) -> dict | None:
        """Refuse when the AI fills in a date, time, group size or length the guest never gave (booking_guard.py)."""
        if self.guest_said is None:
            return None
        missing = booking_guard.unsaid(self.guest_said, now=self.now_fn(), **details)
        return booking_guard.refusal(missing) if missing else None

    def tool_check_tables(self, branch: str, date: str, time: str, party_size: int, stay_minutes: int | None = None) -> dict:
        refused = self._unsaid(date=date, time=time, party_size=party_size, stay_minutes=stay_minutes)
        if refused:
            return refused
        result = booking_service.availability(self.db, branch=branch, date=date, time=time, party_size=party_size,
                                              stay_minutes_wanted=stay_minutes, now_fn=self.now_fn)
        result.pop("tables", None)                    # which table is staff's business; the guest needs yes / no / when
        return result

    def tool_review_booking(self, branch: str, date: str, time: str, party_size: int, guest_name: str | None = None,
                            phone: str | None = None, note: str | None = None, stay_minutes: int | None = None) -> dict:
        refused = self._unsaid(date=date, time=time, party_size=party_size, stay_minutes=stay_minutes)
        if refused:
            return refused
        if self.account:                           # logged in to the app: their saved name and number unless they give others
            guest_name = guest_name or self.account.get("name")
            phone = phone or self.account["_id"]
        if not guest_name or not phone:
            return {"error": "Ask the guest for their " + " and ".join(
                x for x, v in (("name", guest_name), ("mobile number", phone)) if not v) + ", then call review_booking again."}
        details = {"branch": branch, "date": date, "time": time, "party_size": party_size, "guest_name": guest_name,
                   "phone": phone, "note": note, "stay_minutes_wanted": stay_minutes}
        draft = booking_service.prepare_booking(self.db, now_fn=self.now_fn, **details)
        self.booking_review = {"token": secrets.token_urlsafe(12), "turn": self.turn, "details": details}
        choices = " / ".join(str(m) for m in config.RES_STAY_CHOICES)
        summary = {"branch": draft["branch_name"], "date": draft["date"], "time": draft["time"],
                   "party_size": draft["party_size"],
                   "table_for": f"{draft['stay_minutes']} minutes (the guest may choose {choices})",
                   "name": draft["guest"]["name"], "phone": order_service.mask_phone(draft["guest"]["phone"]),
                   "if_late": f"If they are more than {config.RES_GRACE_MINUTES} minutes late, the table is given away."}
        if draft.get("note"):
            summary["note"] = draft["note"]
        return {"review": summary, "status": "NOT BOOKED YET",
                "next_step": "Show this summary and ask the guest to confirm. Call confirm_booking only after they say yes "
                             "in their next message."}

    def tool_confirm_booking(self) -> dict:
        review = self.booking_review
        if review is None:
            return {"error": "There is no reviewed booking. Collect the details, call review_booking and show the summary first."}
        if self.turn <= review["turn"]:
            return {"error": "The guest has not confirmed yet. Show the summary and wait for their reply; call "
                             "confirm_booking only after they confirm in their next message."}
        res = booking_service.create_reservation(
            self.db, source="chat", by="guest (chat)", session_id=self.session_id, client_key=f"chat:{review['token']}",
            now_fn=self.now_fn, **review["details"])
        if res["reservation_no"] not in self.bookings:
            self.bookings.append(res["reservation_no"])
        self.booking_review = None
        return {"booked": True, "booking": booking_service.customer_view(res),
                "message": "Table booked. Give the guest the booking number and the time to arrive by."}

    def tool_my_bookings(self) -> dict:
        if not self.bookings:
            return {"bookings": [], "message": "No table bookings have been made in this chat."}
        booking_service.expire_no_shows(self.db, self.now_fn)
        found = booking_service.list_reservations(self.db, reservation_nos=self.bookings)
        return {"bookings": [booking_service.customer_view(r) for r in found]}

    def tool_cancel_booking(self, reservation_no: str) -> dict:
        res = booking_service.cancel_by_guest(self.db, reservation_no, self.bookings, now_fn=self.now_fn)
        return {"cancelled": True, "booking": booking_service.customer_view(res)}
