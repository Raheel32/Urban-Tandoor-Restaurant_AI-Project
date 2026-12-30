"""The WhatsApp chatbot (docs/WHATSAPP.md): turns WhatsApp messages into the SAME chat the customer app uses.

Nothing about ordering is decided here. Every message goes to ChatService (chatbot/webchat.py), so the menu, cart, deals,
delivery areas, opening hours, bookings, complaints, offers and "talk to staff" follow exactly the app's rules. This file
only translates:

    WhatsApp -> chat          a typed message      -> ChatService.message (the AI answers)
                              a tapped button/row  -> the same action as the app's button (branch, add, menu ...)
                              a voice note         -> written down by Gemini, then "Aap ne kaha: ... sahi hai?" first
    chat -> WhatsApp          the answer text      -> a WhatsApp message (*bold*, not **bold**)
                              the answer buttons   -> up to 3 WhatsApp buttons, or a WhatsApp list (up to 10 rows)
                              the menu             -> a list of categories, then a list of dishes

Who is the customer? WhatsApp has already checked the phone number, so the number IS the account:
    * an app account with this number exists -> it is used (saved addresses, past orders, credits, offers choice)
    * no account -> a "WhatsApp guest" with that number; orders are still saved to the number, so tracking and
      complaints work later and the orders appear in the app if they make an account with the same number
Every WhatsApp number has its own saved chat (whatsapp_chats -> chat_sessions), started again when it expires.

Ids of buttons and list rows say what to do: "branch|UTG-KHI-001", "add|MENU028", "dish|MENU001", "cat|Biryani|0",
"menu|0", "send|Haan, place karo", "checkout", "track|ORD-2026-00012", "deal|DEAL03", "dismiss", "voice|yes",
"rate|ORD-2026-00012|food|5", "ratedish|ORD-2026-00012", "ratedone|ORD-2026-00012" (docs/RATINGS.md).
They only ever do what the customer could also type, so a made-up id can do no harm.
"""
import logging
import re
from datetime import datetime, timedelta, timezone

from pymongo.errors import DuplicateKeyError

from app import config, customers, loyalty, ratings
from app import orders as order_service
from app import whatsapp as wa
from app.common import iso
from . import suggest, voice
from .clock import now_pkt
from .llm import LLMError
from .webchat import ChatError, ChatService

log = logging.getLogger(__name__)

VOICE_KEEP_MINUTES = 15
RATING_KEEP_MINUTES = 30            # a typed "5", or what went wrong, belongs to the rating question for this long
RATING_DISHES_MAX = 8
WA_VOICE_KB_PER_SECOND = 4          # WhatsApp voice notes are about 2-3 KB a second; 4 gives room
HELP_TEXT = ("Main abhi text aur voice notes samajh sakta hoon 🙂 Apna sawal ya order likh dein, ya mic dabaa kar bol dein.")


def _name(raw: str | None) -> str | None:
    """A WhatsApp profile name as an order name: letters and spaces only ('😎 Ali K.' -> 'Ali K'). None if nothing left."""
    text = " ".join(re.sub(r"[^\w\s.'-]|[\d_]", " ", str(raw or "")).split())[:60]
    return text if len(re.findall(r"[^\W\d_]", text)) >= 2 else None


class WhatsAppBot:
    def __init__(self, db, llm, now_fn=now_pkt, client=None):
        self.db, self.now_fn = db, now_fn
        self.svc = ChatService(db, llm, now_fn=now_fn)
        self.c = client or wa.client()
        self.current_account = None

    # ------------------------------------------------------------------ one incoming message
    def handle(self, msg: dict) -> None:
        if not wa.first_time(self.db, msg["id"]):
            return                                        # Meta sent it again: it was handled already
        number = msg["from"]
        wa.mark_read(msg["id"], self.c)
        if not self._take_try(number):
            return
        self.db[wa.CHATS].update_one({"_id": number}, {"$set": {"last_in": iso(self.now_fn()), "name": msg.get("name")},
                                                        "$setOnInsert": {"first_in": iso(self.now_fn())}}, upsert=True)
        account = self.current_account = self.account(number, msg.get("name"))
        try:
            sid = self.chat_for(number, account)
            if msg["type"] == "text":
                self.db[wa.CHATS].update_one({"_id": number}, {"$unset": {"pending_voice": ""}})
                if not self.rating_text(number, account, msg["text"]):
                    self.say(number, sid, account, msg["text"])
            elif msg["type"] == "choice":
                self.choice(number, sid, account, msg["choice"] or "", msg.get("text") or "")
            elif msg["type"] == "audio":
                self.voice_note(number, sid, account, msg)
            else:
                self.send_text(number, HELP_TEXT)
        except ChatError as exc:
            self.send_text(number, str(exc))
        except wa.WhatsAppError as exc:
            log.warning("WhatsApp reply to %s failed: %s", number[-4:], exc)
        except Exception:                                 # the customer always hears something
            log.exception("WhatsApp message failed")
            self.send_text(number, "Maazrat, kuch masla ho gaya. Dobara koshish karein"
                                   + (f" ya {config.RESTAURANT_PHONE} par call karein." if config.RESTAURANT_PHONE else "."))

    def _take_try(self, number: str) -> bool:
        """WHATSAPP_MAX_PER_HOUR messages per number per hour. The customer is told once, then ignored until the hour ends."""
        limit = config.WHATSAPP_MAX_PER_HOUR
        if limit <= 0:
            return True
        now = self.now_fn()
        doc_id = f"wa|{number}|{now:%Y%m%d%H}"
        try:
            doc = self.db["chat_limits"].find_one_and_update(
                {"_id": doc_id}, {"$inc": {"count": 1},
                                  "$setOnInsert": {"expires_at": datetime.now(timezone.utc) + timedelta(days=1)}},
                upsert=True, return_document=True)
        except DuplicateKeyError:
            doc = self.db["chat_limits"].find_one_and_update({"_id": doc_id}, {"$inc": {"count": 1}}, return_document=True)
        count = int((doc or {}).get("count") or 0)
        if count == limit + 1:
            self.send_text(number, f"Aap ne is ghante bohat messages bhej diye hain. {60 - now.minute} minute baad dobara "
                                   "likhein" + (f" ya {config.RESTAURANT_PHONE} par call karein." if config.RESTAURANT_PHONE
                                                else "."))
        return count <= limit

    # ------------------------------------------------------------------ who is it, which chat
    def account(self, number: str, profile_name: str | None) -> dict | None:
        phone = order_service.normalize_phone(number)
        if not phone:
            return None                                   # not a Pakistani mobile: a normal guest chat
        loyalty.proved_on_whatsapp(self.db, phone)
        found = customers.get(self.db, phone)
        if found:
            return found
        return {"_id": phone, "name": _name(profile_name), "addresses": [], "guest": True}

    def chat_for(self, number: str, account) -> str:
        doc = wa.chat_doc(self.db, number) or {}
        sid = doc.get("sid")
        found = self.svc.store.load(sid) if sid else None
        if found is None or found["message_count"] >= config.CHAT_MAX_MESSAGES_PER_SESSION:
            sid = self.svc.start(account=account)["sid"]  # first message, an expired chat, or a full one: a fresh chat
            self.db[wa.CHATS].update_one({"_id": number}, {"$set": {"sid": sid, "live_key": None, "live_sent": 0}})
        return sid

    # ------------------------------------------------------------------ the customer typed (or confirmed) something
    def say(self, number: str, sid: str, account, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        out = self.svc.message(sid, text, account=account)
        if out["reply"].get("to_staff"):
            return                                        # a staff member has this chat: they answer from Live chats
        self.render(number, out)
        wa.mark_live_seen(self.db, number, sid)

    # ------------------------------------------------------------------ a button or list row was tapped
    def choice(self, number: str, sid: str, account, cid: str, title: str) -> None:
        action, _, value = cid.partition("|")
        if action in ("rate", "ratedish", "ratedone"):
            return self.rating_tap(number, account, action, value)
        if action != "voice":
            self._rating_wait(number, None)                # they moved on: the next typed words are not about the rating
        if action == "send":
            return self.say(number, sid, account, value or title)
        if action == "branch":
            return self.render(number, self.svc.set_branch(sid, value, account), lead="Ab kya mangwayenge? 😊")
        if action == "add":
            return self.render(number, self.svc.add(sid, value, 1, account=account))
        if action == "dish":
            return self.add_dish(number, sid, account, value)
        if action == "deal":
            return self.render(number, self.svc.switch_to_deal(sid, value, account))
        if action == "menu":
            return self.categories(number, sid, account, int(value or 0))
        if action == "cat":
            name, _, page = value.rpartition("|")
            return self.dishes(number, sid, account, name, int(page or 0))
        if action == "checkout":
            return self.say(number, sid, account, "Checkout karna hai")
        if action == "points":
            return self.points(number, sid, account, value == "yes")
        if action == "track":
            return self.track(number, sid, account, value)
        if action == "dismiss":
            ctx = self.svc.open(sid, account)
            return self.render(number, {**self.svc.view(ctx), "suggestions": self.svc.suggestions(ctx)},
                               lead="Theek hai 👍 Aur kuch?")
        if action == "voice":
            return self.voice_answer(number, sid, account, value == "yes")
        return self.say(number, sid, account, title)       # anything else: as if they typed the button's words

    def add_dish(self, number: str, sid: str, account, menu_id: str) -> None:
        try:
            out = self.svc.add(sid, menu_id, 1, account=account)
        except ChatError:                                 # needs a size or an option, or a problem: let the AI ask
            item = self.svc.catalog.get(menu_id)
            return self.say(number, sid, account, f"1 {item['item_name']} add kar dein" if item else "Menu dikhao")
        self.render(number, out)

    # ------------------------------------------------------------------ the menu as WhatsApp lists
    def categories(self, number: str, sid: str, account, page: int = 0) -> None:
        ctx = self.svc.open(sid, account)
        if not ctx.agent.cart.branch_id:
            return self.render(number, {**self.svc.view(ctx), "suggestions": self.svc.suggestions(ctx)},
                               lead="Pehle branch chun lein:")
        sections = [s for s in self.svc.menu(ctx.agent.cart.branch_id)["sections"] if any(i["can_add"] for i in s["items"])]
        rows, more = self._page([{"id": f"cat|{s['category']}|0", "title": s["category"],
                                  "description": f"{sum(i['can_add'] for i in s['items'])} dishes"} for s in sections], page)
        if more:
            rows.append({"id": f"menu|{page + 1}", "title": "Aur categories ➡️"})
        if not rows:
            return self.send_text(number, "Maazrat, is waqt is branch par kuch bhi available nahi hai.")
        wa.send_list(number, f"📋 *{ctx.agent.cart.branch_name}* ka menu. Category chunein:", "Menu", rows, "Categories",
                     self.c)

    def dishes(self, number: str, sid: str, account, category: str, page: int = 0) -> None:
        ctx = self.svc.open(sid, account)
        branch = ctx.agent.cart.branch_id
        section = next((s for s in self.svc.menu(branch)["sections"] if s["category"] == category), None) if branch else None
        if section is None:
            return self.categories(number, sid, account)
        items = [i for i in section["items"] if i["can_add"]]
        rows, more = self._page([{"id": f"dish|{i['menu_id']}", "title": i["name"],
                                  "description": " · ".join(x for x in (
                                      f"Rs {int(float(i['price_pkr'])):,}" if i.get("price_pkr") else "",
                                      i.get("note") or "", (i.get("description") or "")[:50]) if x)} for i in items], page)
        if more:
            rows.append({"id": f"cat|{category}|{page + 1}", "title": "Aur dishes ➡️"})
        wa.send_list(number, f"*{category}*: dish chunein, 1 cart mein chali jayegi. Zyada chahiye toh likh dein "
                             "(jaise \"3 naan\").", "Dishes", rows, category, self.c)

    @staticmethod
    def _page(rows: list, page: int) -> tuple:
        """WhatsApp shows at most 10 rows: 9 per page plus "more"."""
        if len(rows) <= wa.ROWS_MAX and page == 0:
            return rows, False
        start = page * (wa.ROWS_MAX - 1)
        chunk = rows[start:start + wa.ROWS_MAX - 1]
        return chunk, start + wa.ROWS_MAX - 1 < len(rows)

    def points(self, number: str, sid: str, account, use: bool) -> None:
        """"Points: Rs 200 off" under the order summary: the summary again with the new total (docs/LOYALTY.md)."""
        try:
            out = self.svc.use_points(sid, use, account)
        except ChatError as exc:
            return self.send_text(number, f"{exc}")
        # the summary is the whole answer: no chat text needed
        self.render(number, {**out, "reply": {"text": "", "card": out["card"]}})

    def track(self, number: str, sid: str, account, order_no: str) -> None:
        view = self.svc.order(sid, order_no, account)
        steps = "\n".join(("✅ " if s["state"] == "done" else "🔵 " if s["state"] == "current" else "⚪ ") + s["label"]
                          for s in view["steps"])
        self.send_text(number, f"🧾 *{view['order_no']}*\n{view.get('status_text') or ''}\n\n{steps}".strip())

    # ------------------------------------------------------------------ "how was your food?" (docs/RATINGS.md)
    # food -> service -> (1-2 stars: what went wrong?) or (would you like to rate each dish?) -> thanks
    # Every step is saved at once, so a customer who stops half way has still told us something.
    def _rating_wait(self, number: str, order_no: str | None, step: str = "") -> None:
        """Remember what the next typed words answer ("food", "service", "comment"), or forget it (order_no None)."""
        change = {"$set": {"rating_wait": {"order_no": order_no, "step": step, "at": iso(self.now_fn())}}} if order_no \
            else {"$unset": {"rating_wait": ""}}
        self.db[wa.CHATS].update_one({"_id": number}, change)

    def _rating_order(self, number: str, account, order_no: str) -> dict:
        """Only an order that was placed from this WhatsApp number (or its account)."""
        order = self.db[order_service.ORDERS].find_one({"_id": str(order_no or "").upper()})
        if order is None or not (order.get("whatsapp_to") == number
                                 or (account and order.get("customer_account") == account["_id"])):
            raise ChatError("Yeh order is number se nahi hua tha.", 404)
        return order_service.public(order)

    def rating_tap(self, number: str, account, action: str, value: str) -> None:
        parts = value.split("|")
        order = self._rating_order(number, account, parts[0])
        if action == "ratedone":
            self._rating_wait(number, None)
            return self.send_text(number, "Shukriya! 🙏 Phir milte hain.")
        if action == "ratedish":
            return self.rate_next_dish(number, order)
        if len(parts) != 3 or not parts[2].isdigit():
            raise ChatError("Yeh rating samajh nahi aayi. Dobara tap karein.")
        self.save_stars(number, order, parts[1], int(parts[2]))

    def rating_text(self, number: str, account, text: str) -> bool:
        """True when the typed words answered a rating question: a number of stars, or what went wrong."""
        wait = (wa.chat_doc(self.db, number) or {}).get("rating_wait")
        if not wait or not (text or "").strip():
            return False
        self._rating_wait(number, None)
        if self.now_fn() - datetime.fromisoformat(wait["at"]) > timedelta(minutes=RATING_KEEP_MINUTES):
            return False
        order = self._rating_order(number, account, wait["order_no"])
        if wait["step"] == "comment":
            self._save_rating(order, comment=text)
            self.send_text(number, "Shukriya, aap ki baat team tak pohanch gayi hai. Hum isay dekh kar aap ko jawab denge 🙏")
            return True
        typed = text.strip().replace("\ufe0f", "")
        found = re.fullmatch(r"([1-5])\s*(?:/\s*5|stars?|⭐)?", typed, re.I)
        stars = len(typed) if re.fullmatch("⭐{1,5}", typed) else int(found[1]) if found else None
        if stars is None:
            return False                                  # something else ("ek biryani aur"): the normal chat answers
        self.save_stars(number, order, wait["step"], stars)
        return True

    def _save_rating(self, order: dict, **what) -> dict:
        try:
            return ratings.save(self.db, order=order, source="whatsapp", now_fn=self.now_fn, **what)
        except ratings.RatingError as exc:
            raise ChatError("Is order ki rating ka waqt guzar gaya hai." if exc.status == 409 else str(exc), exc.status)

    def save_stars(self, number: str, order: dict, what: str, stars: int) -> None:
        no = order["order_no"]
        if what not in ("food", "service"):
            self._save_rating(order, dishes={what: stars})
            return self.rate_next_dish(number, order)
        r = self._save_rating(order, **{what: stars})
        if what == "food" and not r.get("service"):
            self._rating_wait(number, no, "service")
            word = "Delivery" if order["order_type"] == "delivery" else "Service"
            return wa.send_list(number, f"Khana: {'⭐' * stars}\nAur {word.lower()} kaisi rahi?", "⭐ Rate karein",
                                wa.star_rows(no, "service"), word, self.c)
        if r["low"] and not r.get("comment"):
            return self.ask_what_went_wrong(number, no)
        wa.send_buttons(number, "Shukriya! 🙏 Har dish ko alag rate karna chahenge?",
                        [{"id": f"ratedish|{no}", "title": "🍛 Dishes rate karein"},
                         {"id": f"ratedone|{no}", "title": "Bas, shukriya"}], self.c)

    def ask_what_went_wrong(self, number: str, no: str) -> None:
        self._rating_wait(number, no, "comment")
        wa.send_buttons(number, "Maazrat ke aap ka tajurba achha nahi raha 😔 Team ko bata diya hai. Kya masla hua? "
                                "Yahin likh dein.", [{"id": f"ratedone|{no}", "title": "Rehne dein"}], self.c)

    def rate_next_dish(self, number: str, order: dict) -> None:
        no = order["order_no"]
        r = ratings.get(self.db, no) or {}
        done = {d["menu_id"] for d in r.get("dishes") or []}
        left = [d for d in ratings.rateable(order)[:RATING_DISHES_MAX] if d["menu_id"] not in done]
        if left:
            return wa.send_list(number, f"*{left[0]['name']}* kaisa laga?", "⭐ Rate karein",
                                wa.star_rows(no, left[0]["menu_id"]), left[0]["name"], self.c)
        if r.get("low") and not r.get("comment"):
            return self.ask_what_went_wrong(number, no)
        self._rating_wait(number, None)
        self.send_text(number, "Shukriya! ⭐ Aap ki rating se hum behtar hote hain.")

    # ------------------------------------------------------------------ voice notes: understand, then confirm
    def voice_note(self, number: str, sid: str, account, msg: dict) -> None:
        if not config.VOICE_ENABLED or self.svc.llm is None or not hasattr(self.svc.llm, "transcribe"):
            return self.send_text(number, "Maazrat, abhi voice notes nahi sun sakta. Please type kar dein.")
        seconds = config.VOICE_MAX_SECONDS
        try:
            audio, mime = self.c.media(msg["media_id"], min(seconds * WA_VOICE_KB_PER_SECOND, config.VOICE_MAX_KB) * 1024)
        except wa.WhatsAppError as exc:
            if "too big" in str(exc):
                return self.send_text(number, f"Voice note {seconds} second se chhota rakhein, ya type kar dein.")
            raise
        try:
            kind = voice.check(audio, mime or msg.get("mime"))
            voice.take_try(self.db, (account or {}).get("_id") or number, now_fn=self.now_fn)
            text = voice.transcribe(self.svc.llm, audio, kind)
        except voice.VoiceError as exc:
            return self.send_text(number, str(exc))
        except LLMError as exc:
            return self.send_text(number, str(exc))
        self.db[wa.CHATS].update_one({"_id": number}, {"$set": {"pending_voice": {"text": text, "at": iso(self.now_fn())}}})
        wa.send_buttons(number, f"🎤 Aap ne kaha:\n\"{text}\"\n\nSahi hai?",
                        [{"id": "voice|yes", "title": "✅ Haan, bhej do"}, {"id": "voice|no", "title": "✏️ Nahi"}], self.c)

    def voice_answer(self, number: str, sid: str, account, yes: bool) -> None:
        doc = wa.chat_doc(self.db, number) or {}
        pending = doc.get("pending_voice") or {}
        self.db[wa.CHATS].update_one({"_id": number}, {"$unset": {"pending_voice": ""}})
        fresh = pending.get("at") and self.now_fn() - datetime.fromisoformat(pending["at"]) < timedelta(
            minutes=VOICE_KEEP_MINUTES)
        if not yes:
            return self.send_text(number, "Theek hai, sahi baat type kar dein ✍️")
        if not pending.get("text") or not fresh:
            return self.send_text(number, "Yeh voice note purana ho gaya. Dobara bol dein ya type kar dein.")
        if not self.rating_text(number, account, pending["text"]):
            self.say(number, sid, account, pending["text"])

    # ------------------------------------------------------------------ chat -> WhatsApp
    def send_text(self, number: str, text: str) -> None:
        wa.send_text(number, text, self.c)

    def render(self, number: str, out: dict, lead: str | None = None) -> None:
        """One answer of the chat as (usually) ONE WhatsApp message: text + buttons, or text + a list.
        Fewer messages = lower Meta bill (every delivered message counts)."""
        self._tag_orders(number, out.get("orders") or [])
        reply = out.get("reply") or {}
        parts = [n for n in out.get("notices") or []]
        if out.get("message"):
            parts.append(out["message"])
        if reply.get("text"):
            parts.append(reply["text"])
        if lead:
            parts.append(lead)
        card = reply.get("card")
        if card and card.get("kind") == "review":
            parts.append(self.review_text(card))
        elif card and card.get("kind") == "order" and card.get("order"):
            o = card["order"]
            parts.append(f"🧾 *{o['order_no']}* · Total Rs {int(float(o.get('total_pkr') or 0)):,} · "
                         f"{o.get('status_text') or ''}")
        sug = out.get("suggestions") or {}
        if sug.get("upsell"):
            parts.append(f"{sug['upsell']['text']} *{sug['upsell']['name']}* (Rs {int(float(sug['upsell']['price_pkr'])):,})")
        body = "\n\n".join(p.strip() for p in parts if p and p.strip()) or "👍"
        options = self.options(sug)
        if sug.get("deal_hint"):
            body += f"\n\n💡 {sug['deal_hint']['text']}"
            options = [{"id": f"deal|{sug['deal_hint']['deal_id']}", "title": "Deal mein switch"}] + options
        if card and card.get("kind") == "menu":            # the AI showed the menu: open it as a WhatsApp list
            if body != "👍":
                self.send_text(number, body)
            sid = out.get("sid")
            if card.get("category") and sid:
                return self.dishes(number, sid, self.current_account, card["category"])
            return self.categories(number, sid, self.current_account) if sid else None
        if not options:
            return self.send_text(number, body)
        if len(options) <= wa.BUTTONS_MAX:
            return wa.send_buttons(number, body, options, self.c)
        wa.send_list(number, body, "Options", [{"id": o["id"], "title": o["title"]} for o in options], "Choose", self.c)

    @staticmethod
    def options(sug: dict) -> list:
        """The app's answer buttons as WhatsApp button ids."""
        out = []
        for r in sug.get("quick_replies") or []:
            action, value, label = r.get("action"), r.get("value"), r.get("label") or ""
            if action == "send":
                out.append({"id": f"send|{value or label}"[:256], "title": label})
            elif action in ("branch", "add", "track", "points"):
                out.append({"id": f"{action}|{value}", "title": label})
            elif action == "menu":
                out.append({"id": "menu|0", "title": label})
            elif action in ("checkout", "dismiss"):
                out.append({"id": action, "title": label})
        return out

    @staticmethod
    def review_text(card: dict) -> str:
        lines = []
        for ln in card.get("lines") or []:
            extra = " ".join(x for x in (f"({ln['size']})" if ln.get("size") else "",
                                         ("+ " + ", ".join(ln["add_ons"])) if ln.get("add_ons") else "") if x)
            lines.append(f"• {ln['qty']} × {ln['item']} {extra}".rstrip() + f" — Rs {int(float(ln['line_total_pkr'])):,}")
        money = [f"Subtotal: Rs {int(float(card.get('subtotal_pkr') or 0)):,}"]
        if card.get("delivery_fee_pkr") is not None:
            fee = float(card["delivery_fee_pkr"] or 0)
            money.append(f"Delivery: {'Free' if not fee else f'Rs {int(fee):,}'}")
        if card.get("promo"):
            money.append(f"🏷️ Code {card['promo']['code']}: -Rs {int(card['promo']['discount_pkr']):,}")
        if card.get("points_used"):
            money.append(f"🎁 Points: -Rs {int(card['points_used']):,}")
        money.append(f"*Total: Rs {int(float(card.get('total_pkr') or 0)):,}*")
        kind = {"delivery": "🛵 Delivery", "pickup": "🛍️ Pickup", "dine_in": "🍽️ Dine-in"}.get(card.get("order_type"), "")
        return f"🧾 *Order summary* {('· ' + kind) if kind else ''} {('· ' + card['branch']) if card.get('branch') else ''}\n" \
               + "\n".join(lines) + "\n" + "\n".join(money)

    def _tag_orders(self, number: str, order_nos: list) -> None:
        """Orders placed in this WhatsApp chat get their status updates on WhatsApp (app/whatsapp.py order_update)."""
        for no in order_nos:
            self.db[order_service.ORDERS].update_one({"_id": no, "whatsapp_to": {"$exists": False}},
                                                     {"$set": {"whatsapp_to": number}})


def process(db, llm, messages: list, client=None, now_fn=now_pkt) -> None:
    """Handle the messages of one webhook call (run after Meta already got its quick "OK")."""
    if not messages:
        return
    bot = WhatsAppBot(db, llm, now_fn=now_fn, client=client)
    for msg in messages:
        bot.handle(msg)
