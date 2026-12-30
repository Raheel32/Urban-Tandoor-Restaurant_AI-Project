"""
/chat and /customer - the API behind the customer app (React). See docs/APP_API.md for every request and answer.

    GET    /chat/settings                       names, order types, payment choices, PIN length ...
    GET    /chat/branches                       GET /chat/menu?branch=PECHS       GET /chat/images/{menu_id}
    GET    /chat/delivery/areas                 the delivery areas: fee, minimum order, free delivery, minutes
    GET    /chat/deals?branch=                  the deals on offer        POST /chat/{sid}/cart/deal | cart/deal/switch
    POST   /chat/{sid}/staff                    talk to a real person     GET  /chat/{sid}/live  (poll while staff answer)
    POST   /chat/{sid}/orders/{no}/complaint    report a problem with an order (docs/COMPLAINTS.md)
    POST   /chat/{sid}/orders/{no}/rating       food and service stars, dishes, a comment (docs/RATINGS.md)
    GET    /chat/{sid}/rating-question          the finished order to ask about now, if any
    POST   /chat/session                        {"sid": optional}  start a new chat or resume a saved one
    DELETE /chat/{sid}                          delete a saved chat
    POST   /chat/{sid}/message                  {"text"}    the only call that uses the AI
    POST   /chat/{sid}/cart/branch | cart/add | cart/set      DELETE /chat/{sid}/cart   (branch: {"move": true} keeps the cart)
    POST   /chat/{sid}/table | table/pin | table/ask      GET | DELETE /chat/{sid}/table   (docs/QR_TABLES.md)
    POST   /chat/{sid}/reorder                  {"order_no"}  ("Dobara", logged in)
    POST   /chat/{sid}/checkout/review          the order details -> summary + token (nothing sent yet)
    POST   /chat/{sid}/checkout/points          {"use": true|false}  -> the same summary with loyalty points used or kept
    POST   /chat/{sid}/checkout/place           {"token", "new_pin"?, "remember"?}  -> the order is sent
    GET    /chat/{sid}/orders/{order_no}        live status and steps          POST .../cancel  (only while waiting)

    POST   /customer/register | /customer/login   {"phone", "pin", "name"?, "remember"?}  -> {"token", "account"}
    POST   /customer/logout     GET /customer/me     POST/DELETE /customer/me/addresses     POST /customer/me/pin
    POST   /customer/me/forget  {"pin"}  delete the account ("Forget me")

The chat id (sid) is the key to a chat, like the ?sid= link of the Streamlit chat. Being logged in is separate: send
Authorization: Bearer <customer token>. Everything here is public (customers use it); the limits in app/abuse.py and the
PIN lockout in app/customers.py protect it.
"""
import re
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from pymongo.database import Database

from .. import abuse, banners, config, customers, loyalty, marketing, push, rewards
from ..db import get_db
from chatbot.imagestore import ImageStore
from chatbot.webchat import MENU_ID_RE, ChatError, ChatService, public_settings

router = APIRouter(prefix="/chat", tags=["Customer app: chat"])
account_router = APIRouter(prefix="/customer", tags=["Customer app: account"])

_llm = None


def get_chat_llm():
    """The AI model, made once per process. Tests replace this dependency with a scripted model."""
    global _llm
    if _llm is None:
        try:
            from chatbot.llm import GeminiLLM
            _llm = GeminiLLM()
        except Exception as exc:
            raise HTTPException(503, f"The assistant is not available right now ({str(exc)[:120]}).")
    return _llm


def service(db: Database = Depends(get_db), llm=Depends(get_chat_llm)) -> ChatService:
    return run(ChatService, db, llm)


def no_ai_service(db: Database = Depends(get_db)) -> ChatService:
    return run(ChatService, db, None)                    # menu, pictures, account: no AI needed


def current_customer(authorization: str | None = Header(None, description="Bearer <customer token>"),
                     db: Database = Depends(get_db)) -> dict | None:
    """The logged-in customer, or None. A token that no longer works is a 401, so the app knows to forget it."""
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    account = customers.account_for_token(db, token.strip()) if scheme.lower() == "bearer" else None
    if account is None:
        raise HTTPException(401, "Your login has expired. Please log in again.", headers={"WWW-Authenticate": "Bearer"})
    return account


def need_customer(account: dict | None = Depends(current_customer)) -> dict:
    if account is None:
        raise HTTPException(401, "Please log in first.", headers={"WWW-Authenticate": "Bearer"})
    return account


def client_ip(request: Request) -> str | None:
    """The visitor's internet address (hashed later; only used for limits). Behind a proxy set API_TRUST_PROXY=true."""
    if config.API_TRUST_PROXY:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ChatError as exc:
        raise HTTPException(exc.status, str(exc))
    except customers.CustomerError as exc:
        raise HTTPException(exc.status, str(exc))
    except abuse.LimitReached as exc:
        raise HTTPException(429, str(exc))


# ---------------------------------------------------------------- request bodies
class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SessionIn(Strict):
    sid: str | None = Field(None, max_length=64, description="A saved chat to resume (optional)")


class MessageIn(Strict):
    text: str = Field(min_length=1, max_length=2000)


class BranchIn(Strict):
    branch: str = Field(min_length=1, max_length=80, description="Branch name or id, e.g. PECHS")
    move: bool = Field(False, description="The cart has dishes: move them to this branch (its prices and stock)")


class AddIn(Strict):
    menu_id: str = Field(min_length=1, max_length=80)
    quantity: int = Field(1, ge=1, le=50)
    variant_id: str | None = Field(None, max_length=40, description="Size id or name (only when a dish has several)")
    addon_ids: list[str] = Field(default_factory=list, max_length=10)
    notes: str | None = Field(None, max_length=200)


class DealIn(Strict):
    deal_id: str = Field(min_length=3, max_length=20)
    quantity: int = Field(1, ge=1, le=20)
    choices: list[str] = Field(default_factory=list, max_length=6, description="One menu_id per choice of the deal")


class DealSwitchIn(Strict):
    deal_id: str = Field(min_length=3, max_length=20)


class StaffIn(Strict):
    reason: str | None = Field(None, max_length=200, description="Optional: what the customer needs help with")


class TableIn(Strict):
    code: str = Field(min_length=8, max_length=40, description="The code in the QR link")


class TablePinIn(Strict):
    pin: str = Field(min_length=4, max_length=10)
    table_no: int | None = Field(None, ge=1, le=500)


class TableAskIn(Strict):
    kind: Literal["waiter", "bill", "paid"]


class BookIn(Strict):
    branch: str = Field(min_length=1, max_length=60)
    date: str = Field(max_length=10)
    time: str = Field(max_length=8)
    guests: int = Field(ge=1, le=100)
    table_no: int | None = Field(None, ge=1, le=500, description="Picked on the map; empty = any free table")
    name: str | None = Field(None, max_length=60, description="Not needed when logged in")
    phone: str | None = Field(None, max_length=20, description="Not needed when logged in")
    note: str | None = Field(None, max_length=200)
    key: str = Field(min_length=16, max_length=64, description="Random, made once per form: pressing twice books once")


class ComplaintIn(Strict):
    kind: str = Field(description="late | wrong_item | missing_item | quality | rider | other")
    text: str = Field(min_length=5, max_length=500, description="What went wrong, in the customer's words")


class DishStars(Strict):
    menu_id: str = Field(min_length=1, max_length=80)
    stars: int = Field(ge=1, le=5)


class RatingIn(Strict):
    food: int = Field(ge=1, le=5)
    service: int = Field(ge=1, le=5, description="Delivery or service")
    dishes: list[DishStars] = Field(default_factory=list, max_length=40, description="Optional: stars per dish")
    comment: str | None = Field(None, max_length=300, description="Only staff see it")


class SetIn(Strict):
    line_id: str = Field(min_length=1, max_length=10)
    quantity: int = Field(ge=0, le=50, description="0 removes the line")


class ReorderIn(Strict):
    order_no: str = Field(min_length=5, max_length=20)


class ReviewIn(Strict):
    order_type: str = Field(description="pickup | delivery | dine_in")
    name: str | None = Field(None, max_length=60, description="Not needed when logged in")
    phone: str | None = Field(None, max_length=20, description="Not needed when logged in")
    address: str | None = Field(None, max_length=250)
    address_id: str | None = Field(None, max_length=20, description="A saved address (logged in)")
    area: str | None = Field(None, max_length=80, description="Delivery area (zone_id or name, from /chat/delivery/areas)")
    landmark: str | None = Field(None, max_length=120)
    delivery_instructions: str | None = Field(None, max_length=200)
    pickup_time: str | None = Field(None, max_length=20, description="Pickup only: 'asap' or a time such as 20:30")
    payment: str | None = Field(None, max_length=20, description="cash | card | online")
    note: str | None = Field(None, max_length=200)
    table_no: int | None = Field(None, ge=1, le=500)
    table_pin: str | None = Field(None, max_length=10, description="dine_in: the PIN of the table (once per visit)")
    use_points: bool = Field(False, description="Logged in: use as many loyalty points as possible (docs/LOYALTY.md)")


class PointsIn(Strict):
    use: bool = Field(description="true = use my points on the order in the summary, false = keep them")


class PlaceIn(Strict):
    token: str = Field(min_length=8, max_length=64, description="From checkout/review")
    new_pin: str | None = Field(None, max_length=12, description="Make an account with this PIN (first order)")
    remember: bool = False
    marketing: bool = Field(False, description="The customer ticked 'Send me offers' at checkout")
    ref: str | None = Field(None, max_length=20, description="The code of a friend's link (docs/STAMP_CARD.md)")


# ---------------------------------------------------------------- no chat needed
@router.get("/settings", summary="What the app needs to draw its screens")
def settings(svc: ChatService = Depends(no_ai_service)):
    return {**public_settings(), "loyalty": loyalty.rules(svc.db)}


@router.get("/branches", summary="Branches, with address, hours and whether they take orders")
def branches(svc: ChatService = Depends(no_ai_service)):
    return svc.branches()


@router.get("/deals", summary="The deals on offer; with ?branch= whether each can be ordered there now")
def deals(branch: str | None = None, svc: ChatService = Depends(no_ai_service)):
    return run(svc.deals, branch)


@router.get("/delivery/areas", summary="The delivery areas per branch: fee, minimum order, free-delivery total, minutes")
def delivery_areas(svc: ChatService = Depends(no_ai_service)):
    return svc.delivery_areas()


@router.get("/menu", summary="The menu as picture cards; with ?branch= that branch's prices and live stock")
def menu(branch: str | None = None, svc: ChatService = Depends(no_ai_service)):
    return run(svc.menu, branch)


@router.get("/banners", summary="The banners at the top of the app: the restaurant's photos, then its deals")
def app_banners(branch: str | None = None, svc: ChatService = Depends(no_ai_service)):
    bid = run(svc.branch_id, branch)
    return banners.for_customers(svc.db, svc.catalog, bid, svc.now_fn())


@router.get("/banners/{banner_id}/photo", summary="A banner's photo", response_class=Response)
def banner_photo(banner_id: str, db: Database = Depends(get_db)):
    data = banners.photo(db, banner_id) if re.fullmatch(r"[0-9a-f]{12}", banner_id) else None
    if not data:
        raise HTTPException(404, "No picture.")
    return Response(data, media_type="image/webp", headers={"Cache-Control": "public, max-age=604800"})


@router.get("/images/{menu_id}", summary="A dish picture", response_class=Response)
def image(menu_id: str, db: Database = Depends(get_db)):
    if not MENU_ID_RE.fullmatch(menu_id):
        raise HTTPException(404, "No picture.")
    data = ImageStore(db, cache_size=1).get(menu_id)
    if not data:
        raise HTTPException(404, "No picture.")
    kind = ("image/webp" if data[8:12] == b"WEBP" else "image/png" if data[:4] == b"\x89PNG"
            else "image/jpeg" if data[:2] == b"\xff\xd8" else "application/octet-stream")
    return Response(data, media_type=kind, headers={"Cache-Control": "public, max-age=86400"})


# ---------------------------------------------------------------- the chat
@router.post("/session", summary="Start a new chat, or resume a saved one")
def start(body: SessionIn | None = None, svc: ChatService = Depends(service),
          account: dict | None = Depends(current_customer)):
    return run(svc.start, body.sid if body else None, account)


@router.delete("/{sid}", summary="Delete a saved chat")
def delete(sid: str, svc: ChatService = Depends(no_ai_service)):
    return {"deleted": bool(run(svc.delete, sid))}


@router.post("/{sid}/message", summary="Send a chat message (uses the AI)")
def message(sid: str, body: MessageIn, request: Request, svc: ChatService = Depends(service),
            account: dict | None = Depends(current_customer)):
    return run(svc.message, sid, body.text, ip=client_ip(request), account=account)


@router.post("/{sid}/cart/branch", summary="Choose the branch")
def cart_branch(sid: str, body: BranchIn, svc: ChatService = Depends(service),
                account: dict | None = Depends(current_customer)):
    return run(svc.set_branch, sid, body.branch, account=account, move=body.move)


@router.post("/{sid}/cart/add", summary="Add a dish (the menu's + button; no AI)")
def cart_add(sid: str, body: AddIn, svc: ChatService = Depends(service),
             account: dict | None = Depends(current_customer)):
    return run(svc.add, sid, body.menu_id, body.quantity, body.variant_id, body.addon_ids, body.notes, account=account)


@router.post("/{sid}/voice", summary="A voice note (logged in): its words come back to check; nothing is sent or saved",
             openapi_extra={"requestBody": {"required": True, "content": {"audio/webm": {"schema": {"type": "string",
                                                                                               "format": "binary"}}}}})
async def voice_note(sid: str, request: Request, svc: ChatService = Depends(service),
                     account: dict = Depends(need_customer),
                     x_voice_seconds: float | None = Header(None, description="How long the recording is (the app's timer)")):
    """The raw recording is the request body (Content-Type audio/webm, audio/ogg or audio/mp4). docs/VOICE.md"""
    limit = config.VOICE_MAX_KB * 1024
    if int(request.headers.get("content-length") or 0) > limit:
        raise HTTPException(413, f"The voice note is too long. Please keep it under {config.VOICE_MAX_SECONDS} seconds.")
    audio = bytearray()
    async for chunk in request.stream():                # read at most the limit, never a huge upload into memory
        audio += chunk
        if len(audio) > limit:
            raise HTTPException(413, f"The voice note is too long. Please keep it under {config.VOICE_MAX_SECONDS} seconds.")
    return await run_in_threadpool(run, svc.voice_note, sid, bytes(audio), request.headers.get("content-type"),
                                   seconds=x_voice_seconds, account=account)


@router.post("/{sid}/orders/{order_no}/complaint", summary="Report a problem with one of this customer's orders")
def report_problem(sid: str, order_no: str, body: ComplaintIn, svc: ChatService = Depends(service),
                   account: dict | None = Depends(current_customer)):
    return run(svc.report_problem, sid, order_no, body.kind, body.text, account=account)


@router.post("/{sid}/orders/{order_no}/rating", summary="Rate a completed order; 1-2 stars also open a complaint")
def rate(sid: str, order_no: str, body: RatingIn, svc: ChatService = Depends(service),
         account: dict | None = Depends(current_customer)):
    return run(svc.rate, sid, order_no, body.food, body.service, {d.menu_id: d.stars for d in body.dishes}, body.comment,
               account=account)


@router.get("/{sid}/rating-question", summary="A completed order that is waiting for a rating, or null")
def rating_question(sid: str, svc: ChatService = Depends(service),
                    account: dict | None = Depends(current_customer)):
    return run(svc.rating_question, sid, account=account)


@router.post("/{sid}/table", summary="The guest scanned the QR code of a table (docs/QR_TABLES.md)")
def scan_table(sid: str, body: TableIn, svc: ChatService = Depends(service), account: dict | None = Depends(current_customer)):
    return run(svc.scan_table, sid, body.code, account=account)


@router.get("/{sid}/table", summary="The table: its orders, the total and what was asked for")
def table(sid: str, svc: ChatService = Depends(service), account: dict | None = Depends(current_customer)):
    return run(svc.table, sid, account=account)


@router.delete("/{sid}/table", summary="The guest is not at the table (any more)")
def leave_table(sid: str, svc: ChatService = Depends(service), account: dict | None = Depends(current_customer)):
    return run(svc.leave_table, sid, account=account)


@router.post("/{sid}/table/pin", summary="The table PIN from the waiter; with table_no when the code was not scanned")
def table_pin(sid: str, body: TablePinIn, svc: ChatService = Depends(service), account: dict | None = Depends(current_customer)):
    return run(svc.enter_table_pin, sid, body.pin, body.table_no, account=account)


@router.post("/{sid}/table/ask", summary="Call the waiter, or ask for the bill")
def table_ask(sid: str, body: TableAskIn, svc: ChatService = Depends(service), account: dict | None = Depends(current_customer)):
    return run(svc.ask_at_table, sid, body.kind, account=account)


@router.post("/{sid}/booking", status_code=201, summary="Book a table with the app's form (free times and map: /site/tables, /site/table-map)")
def book_table(sid: str, body: BookIn, request: Request, svc: ChatService = Depends(service),
               account: dict | None = Depends(current_customer), db: Database = Depends(get_db)):
    if not config.RESERVATIONS_ENABLED:
        raise HTTPException(403, "Online booking is switched off. Please call the restaurant.")
    return run(svc.book_table, sid, body.model_dump(), account=account,
               before=lambda: abuse.take_ip_try(db, ip=client_ip(request), kind="booking", per_day=config.SITE_BOOKINGS_PER_IP_DAY))


@router.post("/{sid}/staff", summary="Talk to a real person: a staff member takes over this chat (docs/LIVE_CHAT.md)")
def talk_to_staff(sid: str, body: StaffIn, svc: ChatService = Depends(service),
                  account: dict | None = Depends(current_customer)):
    return run(svc.talk_to_staff, sid, body.reason, account=account)


@router.get("/{sid}/live", summary="Poll while a staff member has the chat: the state and every message")
def live(sid: str, svc: ChatService = Depends(service), account: dict | None = Depends(current_customer)):
    return run(svc.live, sid, account=account)


@router.post("/{sid}/cart/deal", summary="Add a deal (with its choices) to the cart")
def cart_deal(sid: str, body: DealIn, svc: ChatService = Depends(service), account: dict | None = Depends(current_customer)):
    return run(svc.add_deal, sid, body.deal_id, body.quantity, body.choices, account=account)


@router.post("/{sid}/cart/deal/switch", summary="Turn dishes already in the cart into the cheaper deal (the deal hint)")
def cart_deal_switch(sid: str, body: DealSwitchIn, svc: ChatService = Depends(service),
                     account: dict | None = Depends(current_customer)):
    return run(svc.switch_to_deal, sid, body.deal_id, account=account)


@router.post("/{sid}/cart/set", summary="Set a line's quantity (the - / + buttons; 0 removes it)")
def cart_set(sid: str, body: SetIn, svc: ChatService = Depends(service),
             account: dict | None = Depends(current_customer)):
    return run(svc.set_quantity, sid, body.line_id, body.quantity, account=account)


@router.delete("/{sid}/cart", summary="Empty the cart (the branch is kept)")
def cart_clear(sid: str, svc: ChatService = Depends(service), account: dict | None = Depends(current_customer)):
    return run(svc.clear_cart, sid, account=account)


@router.post("/{sid}/reorder", summary="'Dobara': put an earlier order back in the cart (logged in)")
def reorder(sid: str, body: ReorderIn, svc: ChatService = Depends(service), account: dict = Depends(need_customer)):
    return run(svc.reorder, sid, body.order_no, account)


@router.post("/{sid}/checkout/review", summary="Check the order and get its summary (nothing is sent yet)")
def checkout_review(sid: str, body: ReviewIn, svc: ChatService = Depends(service),
                    account: dict | None = Depends(current_customer)):
    details = body.model_dump()
    details["customer_name"] = details.pop("name")
    return run(svc.checkout_review, sid, details, account)


@router.post("/{sid}/checkout/points", summary="Use (or keep) loyalty points: the same order again with the new total")
def checkout_points(sid: str, body: PointsIn, svc: ChatService = Depends(service),
                    account: dict = Depends(need_customer)):
    return run(svc.use_points, sid, body.use, account)


class CodeIn(Strict):
    code: str = Field("", max_length=30, description="Empty = take the code off again")


@router.post("/{sid}/checkout/code", summary="Use a promo code (or take it off): the same order again with the new total")
def checkout_code(sid: str, body: CodeIn, svc: ChatService = Depends(service), account: dict | None = Depends(current_customer)):
    return run(svc.use_code, sid, body.code.strip(), account)


class PushIn(Strict):
    endpoint: str = Field(max_length=1000)
    p256dh: str = Field(max_length=200)
    auth: str = Field(max_length=60)


@router.get("/push/key", summary="The public key the browser needs for messages on the phone")
def push_key(db: Database = Depends(get_db)):
    return {"key": push.public_key(db)}


@router.post("/{sid}/orders/{order_no}/push", summary="Send messages about this order to this phone")
def push_on(sid: str, order_no: str, body: PushIn, svc: ChatService = Depends(service), account: dict | None = Depends(current_customer)):
    return run(svc.push_on, sid, order_no, body.model_dump(), account)


@router.post("/{sid}/checkout/place", summary="Confirm the summary: the order is sent to the restaurant")
def checkout_place(sid: str, body: PlaceIn, request: Request, svc: ChatService = Depends(service),
                   account: dict | None = Depends(current_customer), db: Database = Depends(get_db)):
    if body.new_pin and not account:
        run(customers.check_new_pin, body.new_pin)       # a bad PIN is refused BEFORE the order is sent
        run(abuse.take_ip_try, db, ip=client_ip(request), kind="signup", per_day=config.CUSTOMER_SIGNUPS_PER_IP_DAY)
    return run(svc.checkout_place, sid, body.token, account, new_pin=body.new_pin, remember=body.remember,
               marketing=body.marketing, ref=body.ref)


@router.get("/{sid}/orders/{order_no}", summary="Live status of an order from this chat or your account")
def order(sid: str, order_no: str, svc: ChatService = Depends(service), account: dict | None = Depends(current_customer)):
    return run(svc.order, sid, order_no, account)


@router.get("/{sid}/orders/{order_no}/receipt", summary="The bill / receipt of an order from this chat or your account")
def receipt(sid: str, order_no: str, svc: ChatService = Depends(service),
            account: dict | None = Depends(current_customer)):
    return run(svc.receipt, sid, order_no, account)


@router.post("/{sid}/orders/{order_no}/cancel", summary="Cancel an order while it still waits for the restaurant")
def cancel(sid: str, order_no: str, svc: ChatService = Depends(service), account: dict | None = Depends(current_customer)):
    return run(svc.cancel, sid, order_no, account)


# ---------------------------------------------------------------- customer accounts
class RegisterIn(Strict):
    phone: str = Field(min_length=10, max_length=20)
    name: str = Field(min_length=2, max_length=60)
    pin: str = Field(min_length=4, max_length=12)
    remember: bool = False
    marketing: bool = Field(False, description="The customer ticked 'Send me offers' (never ticked for them)")
    ref: str | None = Field(None, max_length=20, description="The code of a friend's link (docs/STAMP_CARD.md)")


class LoginIn(Strict):
    phone: str = Field(min_length=10, max_length=20)
    pin: str = Field(min_length=1, max_length=12)
    remember: bool = False


class AddressIn(Strict):
    address: str = Field(min_length=10, max_length=250)
    label: str | None = Field(None, max_length=30, description="e.g. Ghar, Office")
    landmark: str | None = Field(None, max_length=120)
    instructions: str | None = Field(None, max_length=200)
    area: str | None = Field(None, max_length=60, description="Delivery area name (from /chat/delivery/areas)")


class PinChangeIn(Strict):
    old_pin: str = Field(min_length=1, max_length=12)
    new_pin: str = Field(min_length=4, max_length=12)


class PinIn(Strict):
    pin: str = Field(min_length=1, max_length=12)


@account_router.post("/register", summary="Make an account (phone + your own PIN) and log in")
def register(body: RegisterIn, request: Request, db: Database = Depends(get_db)):
    run(abuse.take_ip_try, db, ip=client_ip(request), kind="signup", per_day=config.CUSTOMER_SIGNUPS_PER_IP_DAY)
    made = run(customers.register, db, phone=body.phone, name=body.name, pin=body.pin)
    if body.ref:
        rewards.joined_with(db, made["_id"], body.ref)
    if body.marketing:
        marketing.set_consent(db, body.phone, True, source="signup", name=body.name)
    return run(customers.login, db, phone=body.phone, pin=body.pin, remember=body.remember)


@account_router.post("/login", summary="Log in with phone + PIN")
def login(body: LoginIn, request: Request, db: Database = Depends(get_db)):
    run(abuse.take_ip_try, db, ip=client_ip(request), kind="login", per_hour=config.CUSTOMER_LOGIN_TRIES_PER_IP_HOUR)
    return run(customers.login, db, phone=body.phone, pin=body.pin, remember=body.remember)


@account_router.post("/logout", summary="Log out on this device")
def logout(authorization: str | None = Header(None), db: Database = Depends(get_db)):
    token = (authorization or "").partition(" ")[2].strip()
    if token:
        customers.logout(db, token)
    return {"logged_out": True}


@account_router.get("/me", summary="Your account: name, saved addresses and orders (with 'Dobara')")
def me(account: dict = Depends(need_customer), svc: ChatService = Depends(no_ai_service)):
    return svc.account_view(account)


@account_router.post("/me/addresses", summary="Save a delivery address (newest first; the oldest drops after 3)")
def add_address(body: AddressIn, account: dict = Depends(need_customer), db: Database = Depends(get_db)):
    return {"addresses": run(customers.remember_address, db, account["_id"], address=body.address, label=body.label,
                             landmark=body.landmark, instructions=body.instructions, area=body.area)}


@account_router.delete("/me/addresses/{address_id}", summary="Remove a saved address")
def remove_address(address_id: str, account: dict = Depends(need_customer), db: Database = Depends(get_db)):
    if not re.fullmatch(r"[a-f0-9]{1,16}", address_id):
        raise HTTPException(404, "That address was not found.")
    return {"addresses": run(customers.remove_address, db, account["_id"], address_id)}


class OffersIn(Strict):
    ok: bool = Field(description="true = send me offers and new deals; false = stop")


@account_router.post("/me/marketing", summary="Offers and new deals: switch on or off (docs/MARKETING.md)")
def set_offers(body: OffersIn, account: dict = Depends(need_customer), db: Database = Depends(get_db)):
    return {"marketing": marketing.set_consent(db, account["_id"], body.ok, source="account", name=account.get("name"))}


@account_router.post("/me/pin", summary="Change your PIN")
def change_pin(body: PinChangeIn, account: dict = Depends(need_customer), db: Database = Depends(get_db)):
    run(customers.change_pin, db, account["_id"], body.old_pin, body.new_pin)
    return {"changed": True}


@account_router.post("/me/forget", summary="'Forget me': delete your account (orders stay with the restaurant)")
def forget(body: PinIn, account: dict = Depends(need_customer), db: Database = Depends(get_db)):
    run(customers.forget, db, account["_id"], body.pin)
    return {"deleted": True}
