"""
The customer app's chat, without Streamlit (used by app/routers/chat.py; see docs/APP_API.md).

The Streamlit page keeps the agent in memory between clicks. An API cannot: every request may land on a fresh process. So
each request
    1. loads the saved chat (chat_sessions, the same documents and the same 24-hour expiry as the Streamlit chat),
    2. rebuilds the agent and cart from it - through the normal cart rules, so prices and stock are checked again,
    3. does ONE thing (a chat message, a cart button, checkout ...),
    4. saves the chat again and returns what the app must show.

Two extra things are saved for the app (they live only in the saved chat, never in the AI's prompt):
    _turn    the customer-message counter, so "review in one message, confirm in a LATER one" still holds across requests
    _review  the order summary waiting for "yes", for CHAT_REVIEW_MINUTES at most
    _booking_review  the same for a table-booking summary
    _upsold  dishes already suggested, so the same upsell never comes twice

The rules themselves are not here: cart (chatbot/cart.py), orders (app/orders.py), limits (app/abuse.py) and accounts
(app/customers.py) decide everything, exactly as for the Streamlit chat. Checkout from the app's screen calls the SAME
review_order / place_order tools the AI uses, so both ways follow one set of rules.
"""
import hmac
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import timedelta

from app import abuse, complaints, config, customers, delivery, hours, livechat, loyalty, ratings
from app import reservations, table_access
from app import bills as bill_service
from app import push
from app import raast, rewards
from app import marketing as marketing_consent
from app import deals as deal_service
from app import orders as order_service
from app.common import find_branch, iso
from app.embeddings import get_embedder
from . import cards, persona, suggest, voice
from .agent import ChatAgent
from .cart import CartError
from .catalog import Catalog
from .clock import now_pkt
from .imagestore import ImageStore
from .llm import LLMError
from .sessions import SessionStore, clean_session_id, new_session_id

log = logging.getLogger(__name__)

MENU_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,20}")
STEPS = {
    "delivery": [("PENDING", "Order received"), ("CONFIRMED", "Accepted by the restaurant"), ("READY", "Food is ready"),
                 ("OUT_FOR_DELIVERY", "Rider is on the way"), ("COMPLETED", "Delivered")],
    "pickup": [("PENDING", "Order received"), ("CONFIRMED", "Accepted by the restaurant"), ("READY", "Ready for pickup"),
               ("COMPLETED", "Picked up")],
    "dine_in": [("PENDING", "Order received"), ("CONFIRMED", "Accepted by the restaurant"), ("READY", "Ready"),
                ("COMPLETED", "Served")],
}


class ChatError(Exception):
    """Shown to the customer as it is. `status` is the HTTP status the API answers with."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


@dataclass
class Ctx:
    sid: str
    agent: ChatAgent
    count: int = 0                                   # customer messages sent in this chat
    notices: list = field(default_factory=list)      # e.g. "Beef Biryani was removed from your cart: ..."
    upsold: list = field(default_factory=list)
    resumed: bool = True


class ChatService:
    def __init__(self, db, llm, now_fn=now_pkt, embedder_factory=None):
        if not config.CHAT_PERSIST_SESSIONS:
            raise ChatError("The app needs saved chats: set CHAT_PERSIST_SESSIONS=true.", 503)
        self.db, self.llm, self.now_fn = db, llm, now_fn
        self.embedder_factory = embedder_factory or get_embedder
        self.store = SessionStore(db)
        self.catalog = Catalog(db)
        self._image_links: dict | None = None

    # ------------------------------------------------------------------ loading and saving a chat
    def _agent(self, sid: str, account: dict | None) -> ChatAgent:
        from .tools import ToolBox
        box = ToolBox(self.db, embedder_factory=self.embedder_factory, now_fn=self.now_fn, catalog=self.catalog,
                      session_id=sid)
        agent = ChatAgent(self.llm, box, now_fn=self.now_fn, summarize_overflow=True)
        box.account = account
        return agent

    def open(self, sid, account: dict | None = None) -> Ctx:
        clean = clean_session_id(sid)
        found = self.store.load(clean) if clean else None
        if found is None:
            raise ChatError("This chat was not found. It may have expired (chats are kept "
                            f"{config.CHAT_SESSION_TTL_HOURS:g} hours after the last message). Please start a new chat.", 404)
        return self._restore(clean, found, account)

    def _restore(self, sid: str, found: dict, account: dict | None) -> Ctx:
        agent = self._agent(sid, account)
        state = found["state"] or {}
        notices = agent.import_state(state)
        box = agent.toolbox
        box.account = account                         # import_state resets the chat, not who is logged in
        box.turn = int(state.get("_turn") or 0)
        review = state.get("_review")
        if isinstance(review, dict) and time.time() - float(review.get("at") or 0) < config.CHAT_REVIEW_MINUTES * 60:
            box.review = {k: review.get(k) for k in ("token", "turn", "cart", "details")}
        booking = state.get("_booking_review")          # a table-booking summary waiting for "yes" (same idea)
        if isinstance(booking, dict) and time.time() - float(booking.get("at") or 0) < config.CHAT_REVIEW_MINUTES * 60:
            box.booking_review = {k: booking.get(k) for k in ("token", "turn", "details")}
        table = state.get("_table")
        if isinstance(table, dict) and table.get("branch_id") and table.get("table_no"):
            box.table = {k: table.get(k) for k in ("branch_id", "table_no", "visit")}
        upsold = [m for m in state.get("_upsold") or [] if isinstance(m, str)][-30:]
        return Ctx(sid, agent, found["message_count"], notices, upsold)

    def save(self, ctx: Ctx) -> None:
        box = ctx.agent.toolbox
        state = ctx.agent.export_state()
        state["_turn"] = box.turn
        if box.review:
            state["_review"] = {**box.review, "at": time.time()}
        if box.booking_review:
            state["_booking_review"] = {**box.booking_review, "at": time.time()}
        if box.table:
            state["_table"] = box.table
        state["_upsold"] = ctx.upsold[-30:]
        self.store.save(ctx.sid, state, ctx.count)

    def start(self, requested=None, account: dict | None = None) -> dict:
        """Resume the chat `requested` (when it still exists) or start a new one. An old chat that ended needs
        no message: the greeting of the new chat is enough ("resumed" is False). Returns everything the app shows."""
        clean = clean_session_id(requested) if requested else None
        found = self.store.load(clean) if clean else None
        if found is not None:
            ctx = self._restore(clean, found, account)
        else:
            ctx = Ctx(new_session_id(), self._agent("", account), resumed=False)
            ctx.agent.toolbox.session_id = ctx.sid
        self.save(ctx)
        last_card = next((m.get("card") for m in reversed(ctx.agent.transcript) if m["role"] == "assistant"), None)
        return {**self.view(ctx), "resumed": ctx.resumed, "messages": self.messages(ctx),
                "suggestions": self.suggestions(ctx, card=last_card)}

    def delete(self, sid) -> bool:
        return self.store.delete(sid)

    # ------------------------------------------------------------------ what the app is sent
    def image_url(self, menu_id: str | None) -> str | None:
        if self._image_links is None:
            self._image_links = ImageStore(self.db).links()
        return self._image_links.get(menu_id)

    def cart_view(self, ctx: Ctx) -> dict:
        c = ctx.agent.cart.summary()
        return {"branch": {"id": ctx.agent.cart.branch_id, "name": c["branch"]} if ctx.agent.cart.branch_id else None,
                "lines": [{**{k: ln[k] for k in ("line_id", "menu_id", "item", "size", "add_ons", "qty", "unit_price_pkr",
                                                  "line_total_pkr", "notes")},
                           **({"deal_id": ln["deal_id"], "includes": ln["includes"]} if ln.get("deal_id") else {}),
                           "image": None if ln.get("deal_id") else self.image_url(ln["menu_id"])}
                          for ln in c["lines"]],
                "items_count": c["items_count"], "subtotal_pkr": c["subtotal_pkr"],
                "not_included": c["not_included"]}

    def live_public(self, live: dict | None) -> dict | None:
        """The talk-to-staff part as the app shows it (app/livechat.py). None = never asked for staff."""
        if not live:
            return None
        return {"state": live.get("state"), "staff_name": (live.get("picked_by") or "").split(" ")[0] or None,
                "asked_at": live.get("asked_at"), "end_reason": live.get("end_reason"),
                "phone": config.RESTAURANT_PHONE or None}

    def view(self, ctx: Ctx) -> dict:
        acc = ctx.agent.toolbox.account
        live = livechat.current(self.db, ctx.sid, self.now_fn)
        return {"sid": ctx.sid, "cart": self.cart_view(ctx), "orders": list(ctx.agent.toolbox.orders),
                "live": self.live_public(live), "live_chat": config.LIVE_CHAT_ENABLED,
                "bookings": list(ctx.agent.toolbox.bookings),
                "table": table_access.guest_view(self.db, ctx.agent.toolbox.table),
                "account": {"name": acc.get("name"), "phone_masked": order_service.mask_phone(acc["_id"])} if acc else None,
                "messages_left": max(0, config.CHAT_MAX_MESSAGES_PER_SESSION - ctx.count),
                "review_waiting": bool(ctx.agent.toolbox.review), "notices": list(ctx.notices)}

    def public_card(self, card: dict | None) -> dict | None:
        """A chat card as the app draws it: pictures added; an order card carries its LIVE status."""
        if not card:
            return None
        if card["kind"] == "review":
            return {**card, "lines": [{**ln, "image": self.image_url(ln.get("menu_id"))} for ln in card["lines"]]}
        if card["kind"] == "order":
            try:
                return {"kind": "order", "order_no": card["order_no"],
                        "order": self.order_view(order_service.get_order(self.db, card["order_no"]))}
            except order_service.OrderError:
                return {"kind": "order", "order_no": card["order_no"], "order": None}
        return card

    def messages(self, ctx: Ctx) -> list:
        out = [{"role": "assistant", "text": persona.greeting()}]
        for m in ctx.agent.transcript:
            out.append({"role": m["role"], "text": m["content"],
                        **({"card": self.public_card(m["card"])} if m.get("card") else {})})
        live = livechat.current(self.db, ctx.sid, self.now_fn)
        if live and not live.get("folded"):           # the talk-to-staff part not yet in the history above
            out += self.live_messages(live)
        return out

    @staticmethod
    def live_messages(live: dict) -> list:
        role = {"customer": "user", "staff": "staff", "assistant": "assistant"}
        return [{"role": role.get(m.get("from"), "assistant"), "text": m.get("text", ""),
                 **({"name": m.get("name")} if m.get("from") == "staff" else {})} for m in live.get("messages") or []]

    # ------------------------------------------------------------------ talk to staff (app/livechat.py)
    def _fold(self, ctx: Ctx) -> None:
        """A talk-to-staff part that has ended goes into the normal chat history (once), so the assistant knows what the
        customer and the staff said when it answers again."""
        live = livechat.current(self.db, ctx.sid, self.now_fn)
        if not live or live.get("state") != livechat.ENDED or live.get("folded"):
            return
        user, answer = [], []
        for m in live.get("messages") or []:
            if m.get("from") == "customer":
                if answer:
                    ctx.agent.record_exchange(" ".join(user) or "(asked to talk to staff)", "\n".join(answer))
                    user, answer = [], []
                user.append(m.get("text", ""))
            else:
                who = f"[Staff {m.get('name')}] " if m.get("from") == "staff" else ""
                answer.append(who + m.get("text", ""))
        if user or answer:
            ctx.agent.record_exchange(" ".join(user) or "(asked to talk to staff)", "\n".join(answer) or "(no reply)")
        self.save(ctx)
        livechat.mark_folded(self.db, ctx.sid)

    def _customer(self, ctx: Ctx) -> dict:
        acc = ctx.agent.toolbox.account
        if acc:
            return {"name": acc.get("name"), "phone_masked": order_service.mask_phone(acc["_id"])}
        for no in reversed(ctx.agent.toolbox.orders):
            try:
                o = order_service.get_order(self.db, no)
                return {"name": o.get("customer_name"), "phone_masked": order_service.mask_phone(o.get("phone"))}
            except order_service.OrderError:
                continue
        return {"name": None, "phone_masked": None}

    def talk_to_staff(self, sid, reason=None, account=None) -> dict:
        ctx = self.open(sid, account)
        self._fold(ctx)
        branch = self.catalog.branch(ctx.agent.cart.branch_id) if ctx.agent.cart.branch_id else None
        try:
            livechat.request(self.db, ctx.sid, branch=branch, customer=self._customer(ctx), reason=reason,
                             now_fn=self.now_fn)
        except livechat.LiveChatError as exc:
            raise ChatError(str(exc), exc.status)
        return {**self.view(ctx), "messages": self.messages(ctx), "suggestions": self.suggestions(ctx)}

    def live(self, sid, account=None) -> dict:
        """What the app polls while a staff chat is open: the state and every message."""
        ctx = self.open(sid, account)
        self._fold(ctx)
        return {"live": self.live_public(livechat.current(self.db, ctx.sid, self.now_fn)), "messages": self.messages(ctx)}

    def suggestions(self, ctx: Ctx, card: dict | None = None, offer: dict | None = None, choices: list | None = None,
                    tool_log: list | None = None, user_text: str = "") -> dict:
        cart = ctx.agent.cart
        if offer:
            offer = {**offer, "image": self.image_url(offer["menu_id"])}
        log_ = tool_log or []
        reviewed = any(e["tool"] == "review_booking" and isinstance(e.get("result"), dict) and e["result"].get("review")
                       for e in log_)
        booking_talk = reviewed or any(e["tool"] in ("check_tables", "review_booking") for e in log_) or bool(
            re.search(r"\b(book|booking|table|reserv)", user_text or "", re.I))
        if choices or reviewed:
            offer = None                             # a question is waiting: no upsell in between
        try:
            hint = suggest.deal_hint(self.catalog, cart, now_fn=self.now_fn)
        except Exception:                                # a suggestion must never break the chat
            log.exception("deal hint failed")
            hint = None
        replies = suggest.quick_replies(branches=self.catalog.branches(), cart_summary=cart.summary(),
                                        branch_id=cart.branch_id, card=card, upsell_offer=offer,
                                        has_orders=bool(ctx.agent.toolbox.orders), choices=choices,
                                        booking_review=reviewed, booking_talk=booking_talk, points=self._points(ctx, card))
        last = user_text or next((m["content"] for m in reversed(ctx.agent.transcript) if m["role"] == "user"), "")
        if suggest.is_urdu(last):                       # an Urdu-script chat: Urdu-script buttons (docs/URDU.md)
            replies = suggest.in_urdu(replies)
        return {"deal_hint": hint, "quick_replies": replies, "urdu": suggest.is_urdu(last), "upsell": offer}

    def _points(self, ctx: Ctx, card: dict | None) -> dict | None:
        """For the button under an order summary: the points used on it, and how many could be (app/loyalty.py)."""
        box = ctx.agent.toolbox
        if (card or {}).get("kind") != "review" or not box.review or not box.account:
            return None
        return {"used": box.review["details"].get("points") or 0,
                "can_use": loyalty.usable(self.db, box.account["_id"], ctx.agent.cart.subtotal())}

    def _offer(self, ctx: Ctx) -> dict | None:
        try:
            offer = suggest.upsell(self.db, self.catalog, ctx.agent.cart, ctx.upsold, now_fn=self.now_fn)
        except Exception:                                # a suggestion must never break the cart
            log.exception("upsell failed")
            return None
        if offer:
            ctx.upsold.append(offer["menu_id"])
        return offer

    # ------------------------------------------------------------------ 1. a chat message (the only step that uses the AI)
    def message(self, sid, text: str, *, ip: str | None = None, account: dict | None = None) -> dict:
        ctx = self.open(sid, account)
        text = (text or "").strip()
        if not text:
            raise ChatError("Please type a message.")
        if ctx.count >= config.CHAT_MAX_MESSAGES_PER_SESSION:
            raise ChatError("This chat has reached its message limit. Please start a new chat or call the restaurant.", 429)
        try:
            abuse.take_message(self.db, chat_id=ctx.sid, ip=ip, now_fn=self.now_fn)
        except abuse.LimitReached as exc:
            raise ChatError(str(exc), 429)
        ctx.count += 1
        live = livechat.current(self.db, ctx.sid, self.now_fn)
        if livechat.is_active(live):                  # a staff member has this chat: the AI stays quiet
            livechat.customer_message(self.db, ctx.sid, text[:config.CHAT_MAX_INPUT_CHARS], now_fn=self.now_fn)
            self.save(ctx)
            return {"reply": {"text": "", "error": False, "card": None, "to_staff": True}, **self.view(ctx),
                    "messages": self.messages(ctx), "suggestions": self.suggestions(ctx)}
        self._fold(ctx)
        reply = ctx.agent.chat(text)
        offer = None
        added = any(e["tool"] == "add_to_cart" and isinstance(e.get("result"), dict) and not e["result"].get("error")
                    for e in reply.tool_log)
        if not reply.error and added:
            offer = self._offer(ctx)
        self.save(ctx)
        return {"reply": {"text": reply.text, "error": reply.error, "card": self.public_card(reply.card)},
                **self.view(ctx), "suggestions": self.suggestions(ctx, card=reply.card, offer=offer, choices=reply.choices,
                                                                  tool_log=reply.tool_log, user_text=text)}

    # ------------------------------------------------------------------ 2. cart buttons (no AI)
    def _cart_step(self, sid, account, action, offer_after: bool = False) -> dict:
        ctx = self.open(sid, account)
        try:
            message = action(ctx.agent.cart)
        except CartError as exc:
            raise ChatError(str(exc))
        offer = self._offer(ctx) if offer_after else None
        self.save(ctx)
        return {"message": message, **self.view(ctx), "suggestions": self.suggestions(ctx, offer=offer)}

    def set_branch(self, sid, branch: str, account=None, move: bool = False) -> dict:
        """Choose the branch. move=True: the cart has dishes and the customer agreed to move them (e.g. the other branch
        delivers to their area): each dish is added again with that branch's prices and stock."""
        def act(cart):
            if move and cart.lines:
                found, notices = cart.move_to_branch(branch)
                return " ".join([f"Cart moved to {found['branch_name']}."] + notices)
            return f"Branch set to {cart.set_branch(branch)['branch_name']}."
        return self._cart_step(sid, account, act)

    def book_table(self, sid, form: dict, account=None, before=None) -> dict:
        """The app's booking form. The booking belongs to this chat, so the AI knows it too ("my booking", "cancel it")."""
        ctx = self.open(sid, account)
        key = f"app:{form['key']}"
        details = {"branch": form["branch"], "date": form["date"], "time": form["time"], "party_size": form["guests"],
                   "guest_name": form.get("name") or (account or {}).get("name"), "note": form.get("note"),
                   "phone": form.get("phone") or (account or {}).get("_id"),
                   "table_nos": [form["table_no"]] if form.get("table_no") else None}
        try:
            if not self.db[reservations.RESERVATIONS].find_one({"client_key": key}, {"_id": 1}):
                reservations.prepare_booking(self.db, now_fn=self.now_fn, **details)       # a typing mistake is not counted
                if before:
                    before()                                                               # the limit per internet address
            res = reservations.create_reservation(self.db, source="app", by="guest (app)", session_id=sid, client_key=key,
                                                  now_fn=self.now_fn, **details)
        except reservations.ReservationError as exc:
            raise ChatError(str(exc), exc.status)
        box, view = ctx.agent.toolbox, reservations.customer_view(res)
        if res["reservation_no"] not in box.bookings:
            box.bookings.append(res["reservation_no"])
            ctx.agent.record_exchange("Table book kar diya", f"Table booked: {view['branch']}, {view['date']} at {view['time']}, "
                                      f"{view['party_size']} guests. Booking number {view['reservation_no']}.", None)
            self.save(ctx)
        return {"booking": view, **self.view(ctx)}

    # ------------------------------------------------------------------ at the table (docs/QR_TABLES.md)
    def _at_table(self, sid, account, step) -> dict:
        ctx = self.open(sid, account)
        try:
            message = step(ctx.agent)
        except (table_access.TableError, CartError) as exc:
            raise ChatError(str(exc), getattr(exc, "status", 422))
        self.save(ctx)
        return {"message": message, **self.view(ctx), "suggestions": self.suggestions(ctx)}

    def scan_table(self, sid, code: str, account=None) -> dict:
        """The guest scanned the QR code on a table: the chat now knows the branch and the table. No PIN yet."""
        def step(agent):
            access, box, cart = table_access.by_code(self.db, code), agent.toolbox, agent.cart
            here = {"branch_id": access["branch_id"], "table_no": access["table_no"]}
            same = box.table and {k: box.table[k] for k in here} == here
            box.table = {**here, "visit": box.table.get("visit") if same else None}
            if cart.branch_id != access["branch_id"]:              # dishes chosen earlier come along, at this branch's prices
                if cart.lines:
                    return " ".join(cart.move_to_branch(access["branch_id"])[1]) or None
                cart.set_branch(access["branch_id"])
            return None
        return self._at_table(sid, account, step)

    def enter_table_pin(self, sid, pin: str, table_no: int | None = None, account=None) -> dict:
        """The PIN from the waiter. With a table number: a guest whose phone could not scan the code."""
        def step(agent):
            box, branch = agent.toolbox, agent.cart.branch_id
            where = (box.table["branch_id"], box.table["table_no"]) if box.table and table_no in (None, box.table["table_no"]) \
                else (branch, table_no)
            if not all(where):
                raise table_access.TableError("Please choose the branch and the table number first.")
            access = table_access.check_pin(self.db, *where, pin, self.now_fn)
            box.table = {"branch_id": access["branch_id"], "table_no": access["table_no"], "visit": access["visit"]}
            return None
        return self._at_table(sid, account, step)

    def ask_at_table(self, sid, kind: str, account=None) -> dict:
        """'Call the waiter' or 'Bring the bill': only from a phone that gave the PIN."""
        def step(agent):
            t = agent.toolbox.table
            if not t or not table_access.valid(self.db, t["branch_id"], t["table_no"], t.get("visit")):
                raise table_access.TableError(table_access.NEED_PIN, 403)
            table_access.ask(self.db, table_access.get(self.db, t["branch_id"], t["table_no"]), kind, self.now_fn)
            return None
        return self._at_table(sid, account, step)

    def leave_table(self, sid, account=None) -> dict:
        def step(agent):
            agent.toolbox.table = None
            return None
        return self._at_table(sid, account, step)

    def table(self, sid, account=None) -> dict:
        """Only the table part: the table page asks for it every few seconds."""
        return {"table": table_access.guest_view(self.db, self.open(sid, account).agent.toolbox.table)}

    def add(self, sid, menu_id: str, quantity=1, variant_id=None, addon_ids=None, notes=None, account=None) -> dict:
        def act(cart):
            item = self.catalog.get(menu_id) or self.catalog.best_by_name(menu_id or "")
            if item is None:
                raise CartError("That dish was not found.")
            line, warnings = cart.add_item(item["menu_id"], quantity, variant_id, addon_ids, notes)
            return " ".join([f"Added {quantity} × {line.item_name}."] + warnings)
        return self._cart_step(sid, account, act, offer_after=True)

    def add_deal(self, sid, deal_id: str, quantity=1, choices=None, account=None) -> dict:
        def act(cart):
            line, _ = cart.add_deal(deal_id, quantity, choices)
            return f"Added {quantity} × {line.item_name}."
        return self._cart_step(sid, account, act)

    def switch_to_deal(self, sid, deal_id: str, account=None) -> dict:
        """The customer tapped "Switch" on the deal hint: those dishes become the deal (Cart.swap_into_deal)."""
        def act(cart):
            line, saving = cart.swap_into_deal(deal_id)
            return f"Switched to {line.item_name}: you save Rs {int(saving):,}."
        return self._cart_step(sid, account, act)

    def set_quantity(self, sid, line_id: str, quantity: int, account=None) -> dict:
        return self._cart_step(sid, account, lambda cart: cart.set_quantity(line_id, quantity))

    def clear_cart(self, sid, account=None) -> dict:
        def act(cart):
            cart.clear()
            return "Cart cleared."
        return self._cart_step(sid, account, act)

    def reorder(self, sid, order_no: str, account: dict | None) -> dict:
        """'Dobara': put an earlier order of this account back in the cart (today's prices and stock apply)."""
        if not account:
            raise ChatError("Please log in to order again.", 401)
        if not customers.owns_order(self.db, account["_id"], order_no):
            raise ChatError("That order was not found in your account.", 404)
        old = order_service.get_order(self.db, str(order_no).strip().upper())
        ctx = self.open(sid, account)
        cart = ctx.agent.cart
        if cart.branch_id != old["branch_id"]:
            if cart.lines:
                raise ChatError(f"Your cart has dishes from {cart.branch_name}. Clear the cart first to order again from "
                                f"{old['branch_name']}.", 409)
            try:
                cart.set_branch(old["branch_id"])
            except CartError as exc:
                raise ChatError(str(exc))
        added, notices = 0, []
        for ln in old["lines"]:
            try:
                if ln.get("deal_id"):
                    cart.add_deal(ln["deal_id"], ln["qty"], ln.get("choices"), ln.get("notes"))
                else:
                    cart.add_item(ln["menu_id"], ln["qty"], ln.get("variant_id"),
                                  [a["addon_id"] for a in ln.get("add_ons") or []], ln.get("notes"))
                added += 1
            except CartError as exc:
                notices.append(f"{ln['item_name']}: {exc}")
        ctx.notices += notices
        self.save(ctx)
        return {"message": f"{added} of {len(old['lines'])} dishes added from {old['order_no']}.", **self.view(ctx),
                "suggestions": self.suggestions(ctx)}

    # ------------------------------------------------------------------ 3. checkout from the app's screen (no AI)
    def checkout_review(self, sid, details: dict, account: dict | None = None) -> dict:
        """Check the order and show its summary. NOTHING is sent to the restaurant yet."""
        ctx = self.open(sid, account)
        details = {k: v for k, v in details.items() if v not in (None, "")}
        address_id = details.pop("address_id", None)
        if address_id:
            if not account:
                raise ChatError("Please log in to use a saved address.", 401)
            try:
                saved = customers.address(self.db, account["_id"], address_id)
            except customers.CustomerError as exc:
                raise ChatError(str(exc), exc.status)
            details.setdefault("address", saved["address"])
            for key, field_name in (("landmark", "landmark"), ("instructions", "delivery_instructions"), ("area", "area")):
                if saved.get(key):
                    details.setdefault(field_name, saved[key])
        return self._review(ctx, details)

    def use_points(self, sid, on: bool, account: dict | None = None) -> dict:
        """The customer switched "use my points" on or off under the summary: the same order, checked again, with the new
        total. (A new summary, so "yes" always belongs to the total the customer saw.)"""
        ctx = self.open(sid, account)
        if not account:
            raise ChatError("Please log in to use your points.", 401)
        waiting = ctx.agent.toolbox.review
        if not waiting:
            raise ChatError("This order summary has expired or changed. Please check your order again.", 409)
        details = {k: v for k, v in waiting["details"].items() if k not in ("branch", "points", "table_visit") and v not in (None, "")}
        return self._review(ctx, {**details, **({"use_points": True} if on else {})},
                            said="Mere points use karein" if on else "Points use na karein")

    def use_code(self, sid, code: str, account: dict | None = None) -> dict:
        """The customer typed a promo code under the summary (or took it off): the same order, checked again."""
        ctx = self.open(sid, account)
        waiting = ctx.agent.toolbox.review
        if not waiting:
            raise ChatError("This order summary has expired or changed. Please check your order again.", 409)
        details = {k: v for k, v in waiting["details"].items() if k not in ("branch", "points", "table_visit", "promo_code") and v not in (None, "")}
        extra = {**({"use_points": True} if waiting["details"].get("points") else {}), **({"promo_code": code} if code else {})}
        return self._review(ctx, {**details, **extra}, said="Promo code lagayein" if code else "Promo code hata dein")

    def push_on(self, sid, order_no: str, subscription: dict, account: dict | None = None) -> dict:
        """Messages on this phone about ONE of the customer's own orders (app/push.py)."""
        ctx = self.open(sid, account)
        number = str(order_no or "").strip().upper()
        if number not in set(self._own_orders(ctx, number)):
            raise ChatError("That order was not placed from this chat or your account.", 404)
        try:
            push.subscribe(self.db, number, subscription, now_fn=self.now_fn)
        except push.PushError as exc:
            raise ChatError(str(exc), exc.status)
        return {"ok": True}

    def _review(self, ctx: Ctx, details: dict, said: str | None = None) -> dict:
        ctx.agent.toolbox.turn += 1                       # the checkout tap counts as a customer step
        result = ctx.agent.toolbox.call("review_order", details)
        if result.get("error"):
            raise ChatError(result["error"].split(" Tell the customer")[0])
        card = cards.card_for_turn([{"tool": "review_order", "args": details, "result": result}], ctx.agent.cart.summary())
        ask = result["review"].get("ask_before_placing")
        ctx.agent.record_exchange(said or f"Checkout: {result['review']['order_type']}",
                                  "Please check your order below, then confirm to send it to the restaurant."
                                  + (f"\n\n{ask}" if ask else ""), card)
        self.save(ctx)
        return {"review": result["review"], "token": ctx.agent.toolbox.review["token"], "card": self.public_card(card),
                **self.view(ctx), "suggestions": self.suggestions(ctx, card=card)}

    def checkout_place(self, sid, token: str, account: dict | None = None, *, new_pin: str | None = None,
                       remember: bool = False, marketing: bool = False, ref: str | None = None) -> dict:
        """The customer confirmed the summary: send the order. Optionally make an account with `new_pin` (first order)."""
        ctx = self.open(sid, account)
        box = ctx.agent.toolbox
        if not box.review or not hmac.compare_digest(str(token or ""), str(box.review.get("token") or "")):
            raise ChatError("This order summary has expired or changed. Please check your order again.", 409)
        box.turn += 1                                     # the confirmation is a new step, after the review
        result = box.call("place_order")
        if result.get("error"):
            self.save(ctx)
            raise ChatError(result["error"], 409)
        order = order_service.get_order(self.db, result["order"]["order_no"])
        card = {"kind": "order", "order_no": order["order_no"]}
        ctx.agent.record_exchange("Haan, place karo", f"Order {order['order_no']} is placed. "
                                                      f"{order_service.status_label(order)}.", card)
        if marketing and order["customer"].get("phone"):   # the customer ticked "Send me offers" (docs/MARKETING.md)
            marketing_consent.set_consent(self.db, order["customer"]["phone"], True, source="checkout",
                                          name=order["customer"].get("name"), now_fn=self.now_fn)
        login = None
        if new_pin and not account:
            login = self._account_from_order(order, new_pin, remember, ref)
            if login.get("account"):
                box.account = customers.get(self.db, login["account"]["phone"])
        self.save(ctx)
        return {"order": self.order_view(order_service.get_order(self.db, order["order_no"])), "login": login,
                **self.view(ctx), "suggestions": self.suggestions(ctx, card=card)}

    def _account_from_order(self, order: dict, pin: str, remember: bool, ref: str | None = None) -> dict:
        """'Create a PIN on your first order': the order's name and number become the account. The order is placed
        already, so a problem here only gives a note; it never undoes the order."""
        phone, name = order["customer"].get("phone"), order["customer"].get("name")
        if not phone:
            return {"error": "A mobile number is needed to make an account."}
        try:
            customers.register(self.db, phone=phone, name=name, pin=pin, now_fn=self.now_fn)
        except customers.CustomerError as exc:
            return {"error": str(exc)}
        if ref:
            rewards.joined_with(self.db, phone, ref, now_fn=self.now_fn)
        self.db[order_service.ORDERS].update_one({"_id": order["order_no"]}, {"$set": {"customer_account": phone}})
        if order.get("delivery"):
            customers.remember_address(self.db, phone, address=order["delivery"]["address"],
                                       landmark=order["delivery"].get("landmark"), area=order["delivery"].get("area"),
                                       instructions=order["delivery"].get("instructions"), now_fn=self.now_fn)
        return customers.login(self.db, phone=phone, pin=pin, remember=remember, now_fn=self.now_fn)

    # ------------------------------------------------------------------ 4. order tracking
    def _own_orders(self, ctx: Ctx, order_no: str) -> list:
        own = list(ctx.agent.toolbox.orders)
        acc = ctx.agent.toolbox.account
        if acc and customers.owns_order(self.db, acc["_id"], order_no):
            own.append(str(order_no).strip().upper())
        return own

    def order(self, sid, order_no: str, account: dict | None = None) -> dict:
        ctx = self.open(sid, account)
        number = str(order_no or "").strip().upper()
        if number not in self._own_orders(ctx, number):
            raise ChatError("That order was not placed from this chat or your account.", 404)
        return self.order_view(order_service.get_order(self.db, number))

    def voice_note(self, sid, audio: bytes, content_type: str | None, *, seconds: float | None = None,
                   account: dict | None = None) -> dict:
        """A voice note -> its words, for the customer to check before sending (chatbot/voice.py). Nothing is saved:
        not the recording, not the text (the text only enters the chat when the customer presses Send)."""
        if account is None:
            raise ChatError("Please log in to send voice notes.", 401)
        ctx = self.open(sid, account)                    # the chat must exist (and be this customer's)
        try:
            mime = voice.check(audio, content_type, seconds)
            voice.take_try(self.db, account["_id"], now_fn=self.now_fn)
            if self.llm is None or not hasattr(self.llm, "transcribe"):
                raise voice.VoiceError("Voice notes are not available right now. Please type your message.", 503)
            text = voice.transcribe(self.llm, audio, mime)
        except voice.VoiceError as exc:
            raise ChatError(str(exc), exc.status)
        except LLMError as exc:
            raise ChatError(str(exc), 503)
        log.info("voice note from chat %s: %d bytes -> %d characters", ctx.sid[:6], len(audio), len(text))
        return {"text": text, "urdu": suggest.is_urdu(text)}

    def report_problem(self, sid, order_no: str, kind: str, text: str, account: dict | None = None) -> dict:
        """The customer reports a problem with one of THEIR orders (app/complaints.py). Staff are alerted."""
        ctx = self.open(sid, account)
        number = str(order_no or "").strip().upper()
        if number not in self._own_orders(ctx, number):
            raise ChatError("That order was not placed from this chat or your account.", 404)
        try:
            complaints.create(self.db, order=order_service.get_order(self.db, number), kind=kind, text=text,
                              source="app", now_fn=self.now_fn)
        except complaints.ComplaintError as exc:
            raise ChatError(str(exc), exc.status)
        return self.order_view(order_service.get_order(self.db, number))

    def rate(self, sid, order_no: str, food: int, service: int, dishes: dict | None = None, comment=None,
             account: dict | None = None) -> dict:
        """The customer rates one of THEIR completed orders (app/ratings.py). 1-2 stars also open a complaint."""
        ctx = self.open(sid, account)
        number = str(order_no or "").strip().upper()
        if number not in self._own_orders(ctx, number):
            raise ChatError("That order was not placed from this chat or your account.", 404)
        order = order_service.get_order(self.db, number)
        try:
            ratings.save(self.db, order=order, food=food, service=service, dishes=dishes, comment=comment,
                         source="app", now_fn=self.now_fn)
        except ratings.RatingError as exc:
            raise ChatError(str(exc), exc.status)
        return self.order_view(order)

    def rating_question(self, sid, account: dict | None = None) -> dict:
        """The order the app should ask about now ("Khana kaisa laga?"), or {"order": None}."""
        ctx = self.open(sid, account)
        numbers = set(ctx.agent.toolbox.orders)
        acc = ctx.agent.toolbox.account
        if acc:
            numbers |= {o["_id"] for o in customers.past_orders(self.db, acc["_id"])}
        found = ratings.waiting(self.db, numbers, self.now_fn)
        return {"order": self.order_view(order_service.public(found)) if found else None}

    def cancel(self, sid, order_no: str, account: dict | None = None) -> dict:
        ctx = self.open(sid, account)
        try:
            order = order_service.cancel_by_customer(self.db, order_no, self._own_orders(ctx, order_no),
                                                     now_fn=self.now_fn)
        except order_service.OrderError as exc:
            raise ChatError(str(exc), exc.status)
        return self.order_view(order)

    def order_view(self, order: dict) -> dict:
        """customer_view + the dishes with pictures + the progress steps for the tracking screen."""
        view = order_service.customer_view(order)
        reached: dict = {}
        for h in order.get("status_history") or []:
            reached.setdefault(h["status"], h["at"])
        steps, current = [], order["status"]
        plan = STEPS.get(order["order_type"], STEPS["pickup"])
        codes = [code for code, _ in plan]
        at = codes.index(current) if current in codes else -1
        for i, (code, label) in enumerate(plan):
            state = "done" if i < at or (i == at and code == "COMPLETED") else "current" if i == at else "todo"
            steps.append({"status": code, "label": label, "state": state, "at": reached.get(code)})
        lines = [{**ln, "image": self.image_url(ln.get("menu_id"))} for ln in cards.order_lines(order)]
        ended = order["status"] in (order_service.REJECTED, order_service.CANCELLED)
        bill = bill_service.bill_summary(bill_service.bill_for_order(self.db, order["order_no"])) if order.get("bill_no") else None
        return {**view, "lines": lines, "steps": steps, "ended": ended, "bill": bill, "raast": raast.for_order(self.db, order, self.now_fn),
                "raast_later": raast.waits_for_call(self.db, order),
                "can_cancel": order["status"] == order_service.PENDING, "poll_seconds": 15,
                "complaint": complaints.customer_view(complaints.for_order(self.db, order["order_no"])),
                "complaint_kinds": complaints.KINDS, "rating": ratings.customer_view(self.db, order, self.now_fn),
                "points": loyalty.order_view(self.db, order)}

    def track(self, order_no, phone) -> dict:
        """The website's "Track order" page: order number AND the phone number it was placed with, for a few days. Shows the
        steps, dishes and total; never the name, address or phone, so a guessed pair gives nothing personal away."""
        wanted, number = order_service.normalize_phone(phone), re.findall(r"\d+", str(order_no or ""))
        order = None
        if wanted and number and len(number[-1]) <= 9:
            since = iso(self.now_fn() - timedelta(days=config.SITE_TRACK_DAYS))
            order = self.db[order_service.ORDERS].find_one(
                {"customer.phone": wanted, "_id": {"$regex": f"-{int(number[-1]):06d}$"}, "created_at": {"$gte": since}},
                sort=[("created_at", -1)])
        if order is None:
            raise ChatError("We can't find an order with this number and phone. Check both, or ask us in the chat.", 404)
        view = self.order_view(order_service.public(order))
        keep = ("order_no", "type", "branch", "status", "status_text", "placed_at", "steps", "ended", "reason", "subtotal_pkr",
                "delivery_fee_pkr", "points_used", "promo", "total_pkr", "payment", "paid", "delivery_minutes", "pickup_time",
                "poll_seconds")
        return {**{k: view[k] for k in keep if k in view},
                "lines": [{k: ln.get(k) for k in ("item", "qty", "size", "add_ons", "includes", "line_total_pkr") if ln.get(k)} for ln in view["lines"]]}

    # ------------------------------------------------------------------ 4b. the bill / receipt
    def receipt(self, sid, order_no: str, account: dict | None = None) -> dict:
        """The bill of one of the customer's orders, as a receipt. A bill that also covers orders that are NOT theirs
        (e.g. a table where friends ordered separately) is not shown: only the restaurant can hand that one out."""
        ctx = self.open(sid, account)
        number = str(order_no or "").strip().upper()
        own = set(self._own_orders(ctx, number))
        if number not in own:
            raise ChatError("That order was not placed from this chat or your account.", 404)
        bill = bill_service.bill_for_order(self.db, number)
        if bill is None:
            raise ChatError("The bill for this order has not been made yet. It appears here as soon as the restaurant "
                            "makes it.", 404)
        acc = ctx.agent.toolbox.account
        others = [n for n in bill["order_nos"] if n not in own and not (acc and customers.owns_order(self.db, acc["_id"], n))]
        if others:
            raise ChatError("This order was billed together with other orders at your table. Please ask the "
                            "restaurant for that receipt.", 403)
        return bill_service.customer_receipt(bill)

    # ------------------------------------------------------------------ 5. menu, branches, settings (no chat needed)
    def branch_id(self, ref) -> str | None:
        if not ref:
            return None
        found = find_branch(self.db, ref)
        if found is None:
            raise ChatError(f"Unknown branch '{ref}'.", 404)
        return found["_id"]

    def menu(self, branch=None) -> dict:
        bid = self.branch_id(branch)
        sections = cards.menu_sections(self.catalog, self.db, bid)
        stars = ratings.public_stars(self.db, self.now_fn)          # only dishes with enough ratings (docs/RATINGS.md)
        for s in sections:
            for item in s["items"]:
                item["image"] = self.image_url(item["menu_id"])
                item["rating"] = stars.get(item["menu_id"])
        return {"branch": bid, "sections": sections,
                "popular": suggest.popular(self.db, sections, bid, now_fn=self.now_fn)}

    def branches(self) -> list:
        out = []
        for b in self.catalog.branches():
            h = hours.public(self.db, b, now_fn=self.now_fn)
            out.append({"id": b["_id"], "name": b["branch_name"], "address": b.get("address_demo") or b.get("address"),
                        "hours": h["hours_text"], "status_text": h["status_text"], "hours_text": h["hours_text"],
                        "open": (b.get("status") or "Active") == "Active" and h["accepting"],
                        "opens_at": h["opens_at"], "closes_at": h["closes_at"]})
        return out

    def deals(self, branch=None) -> list:
        """The deals on offer (approved), with what is inside, the choices, the saving and whether they can be ordered now
        at this branch (app/deals.py). Planned (draft) deals are not listed in the app."""
        bid = self.branch_id(branch)
        return deal_service.list_for_branch(self.db, self.catalog, self.catalog.branch(bid) if bid else None, self.now_fn())

    def delivery_areas(self) -> dict:
        """The areas the app's checkout offers, per branch (app/delivery.py). enabled=False: no areas are set up, any
        address is taken and the restaurant confirms the charge by phone."""
        zones = delivery.list_zones(self.db)
        return {"enabled": bool(zones), "free_above_pkr": config.DELIVERY_FREE_ABOVE_PKR,
                "areas": [{k: z.get(k) for k in ("zone_id", "area", "branch_id", "branch_name", "fee_pkr", "min_order_pkr",
                                                 "free_above_pkr", "eta_minutes", "active")} for z in zones]}

    def account_view(self, account: dict) -> dict:
        orders = []
        for o in customers.past_orders(self.db, account["_id"]):
            orders.append(self.order_view(order_service.public(o)))
        return {**customers.public(account), "orders": orders,
                "marketing": marketing_consent.status(self.db, account["_id"]),
                "loyalty": loyalty.customer_view(self.db, account["_id"])}


def public_settings() -> dict:
    """What the app needs to draw its screens (no secrets)."""
    return {"assistant_name": persona.name(), "greeting": persona.greeting(), "examples": persona.EXAMPLES,
            "orders_enabled": config.ORDERS_ENABLED, "order_types": list(config.ORDER_TYPES),
            "payment_choices": config.PAYMENT_CHOICES, "delivery_fee_pkr": config.DELIVERY_FEE_PKR,
            "delivery_free_above_pkr": config.DELIVERY_FREE_ABOVE_PKR,
            "min_delivery_order_pkr": config.MIN_DELIVERY_ORDER_PKR,
            "pickup_min_lead_minutes": config.ORDER_PICKUP_MIN_LEAD_MINUTES,
            "pickup_max_hours": config.ORDER_PICKUP_MAX_HOURS, "reservations_enabled": config.RESERVATIONS_ENABLED,
            "pin_digits": [config.CUSTOMER_PIN_MIN, config.CUSTOMER_PIN_MAX],
            "remember_days": config.CUSTOMER_REMEMBER_DAYS, "max_addresses": config.CUSTOMER_MAX_ADDRESSES,
            "chat_ttl_hours": config.CHAT_SESSION_TTL_HOURS, "max_message_chars": config.CHAT_MAX_INPUT_CHARS,
            "restaurant_phone": config.RESTAURANT_PHONE or None,
            "voice": {"enabled": config.VOICE_ENABLED, "max_seconds": config.VOICE_MAX_SECONDS,
                      "max_kb": config.VOICE_MAX_KB, "logged_in_only": True}}
