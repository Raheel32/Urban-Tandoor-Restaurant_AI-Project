"""
/bills and /days - the staff / back-office API for money. All rules live in app/bills.py and app/days.py.

    POST /bills                              {"order_nos": [...]} or {"reservation_no": "..."}  -> a new bill
    GET  /bills?branch_id=&status=&business_date=
    GET  /bills/unbilled/{branch_id}         orders that can still be billed
    GET  /bills/{bill_no}                    the bill with all amounts worked out
    GET  /bills/{bill_no}/receipt            plain-text receipt
    GET  /bills/{bill_no}/split?parts=3      what each person pays so the balance is covered exactly
    POST /bills/{bill_no}/discount           {"kind": "percent"|"amount"|"none", "value", "reason", + approval (below)}
    POST /bills/{bill_no}/points             {"phone", "use", "points"}  loyalty points; DELETE takes them off again
    POST /bills/{bill_no}/payments           {"method": "cash"|"card"|"online", "amount", "tip", "received", "reference"}
    POST /bills/{bill_no}/void               {"reason", + approval}

    POST /days/start                         {"branch", "opening_float"}
    GET  /days/current/{branch_id}           the open day with its running totals (no expected cash: the count is blind)
    POST /days/current/{branch_id}/cash-moves {"kind": "IN"|"OUT", "amount", "reason", + approval for OUT}
    POST /days/current/{branch_id}/close     {"counted_cash", "float_left", "note"}
    GET  /days?branch_id=                    past days, newest first
    GET  /days/{day_no}

Same login rule as /orders (app/routers/auth.py). Permissions: bills.manage for bills, payments.take for payments; day.manage for the
day; reading old bills and days is also allowed with reports.view.

Approval (discount, void, cash OUT):
    * logged in as someone with the approval permission (a manager)  -> nothing else to send, you are the approver
    * otherwise send  "approver_username" + "approver_pin"  of a manager (wrong PINs count towards their lockout)
    * before any staff account exists: "approved_by" (a name) and "manager_code" when MANAGER_CODE is set (Phase 3 rule)
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field
from pymongo.database import Database

from .. import bills as bill_svc
from .. import days as day_svc
from .. import loyalty
from ..db import get_db
from .auth import actor, approval, branch_filter, branch_id_of, check_branch, current_staff, need, need_any

bills_router = APIRouter(prefix="/bills", tags=["Bills"], dependencies=[Depends(current_staff)])
days_router = APIRouter(prefix="/days", tags=["Day Close"], dependencies=[Depends(current_staff)])


def _fail(exc):
    raise HTTPException(exc.status, str(exc))


class BillIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_nos: list[str] | None = None
    reservation_no: str | None = None
    by: str = Field("staff", max_length=60)


class DiscountIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str = Field(..., description="percent | amount | none")
    value: float | None = Field(None, gt=0)
    reason: str | None = Field(None, max_length=200)
    approved_by: str | None = Field(None, max_length=60, description="Only before staff logins exist")
    manager_code: str | None = Field(None, max_length=60, description="Only before staff logins exist")
    approver_username: str | None = Field(None, max_length=30, description="A manager's username (if you are not one)")
    approver_pin: str | None = Field(None, max_length=64)
    by: str = Field("staff", max_length=60)


class PointsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    phone: str = Field(..., max_length=20, description="The customer's number (an app account or a WhatsApp customer)")
    use: bool = Field(True, description="false = only add the customer to the bill, so they earn points")
    points: int | None = Field(None, ge=1, description="Leave out: as many as possible")
    by: str = Field("staff", max_length=60)


class PaymentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: str = Field(..., description="cash | card | online")
    amount: float | None = Field(None, gt=0, description="Towards the bill. Empty = everything left")
    tip: float = Field(0, ge=0)
    received: float | None = Field(None, ge=0, description="Cash handed over (cash only); change is worked out")
    reference: str | None = Field(None, max_length=80, description="Card slip / transfer reference")
    by: str = Field("staff", max_length=60)


class VoidIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., max_length=200)
    approved_by: str | None = Field(None, max_length=60, description="Only before staff logins exist")
    manager_code: str | None = Field(None, max_length=60, description="Only before staff logins exist")
    approver_username: str | None = Field(None, max_length=30)
    approver_pin: str | None = Field(None, max_length=64)
    by: str = Field("staff", max_length=60)


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    branch: str
    opening_float: float = Field(..., ge=0)
    by: str = Field("staff", max_length=60)


class CashMoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: str = Field(..., description="IN | OUT")
    amount: float = Field(..., gt=0)
    reason: str = Field(..., max_length=200)
    approved_by: str | None = Field(None, max_length=60, description="OUT, only before staff logins exist")
    manager_code: str | None = Field(None, max_length=60)
    approver_username: str | None = Field(None, max_length=30, description="OUT: a manager's username (if you are not one)")
    approver_pin: str | None = Field(None, max_length=64)
    by: str = Field("staff", max_length=60)


class CloseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    counted_cash: float = Field(..., ge=0)
    float_left: float | None = Field(None, ge=0, description="Cash left in the drawer for the next day (default: the same float)")
    note: str | None = Field(None, max_length=300)
    by: str = Field("staff", max_length=60)


# ------------------------------------------------------------------ bills
@bills_router.post("", status_code=201, summary="Make a bill for orders or for a seated table")
def create_bill(body: BillIn, db: Database = Depends(get_db), user: dict = Depends(need("bills.manage"))):
    first = (db["reservations"].find_one({"_id": body.reservation_no}) if body.reservation_no
             else db["orders"].find_one({"_id": str((body.order_nos or [""])[0]).strip().upper()}))
    check_branch(user, (first or {}).get("branch_id"))
    try:
        return bill_svc.create_bill(db, order_nos=body.order_nos, reservation_no=body.reservation_no, by=actor(user, body.by))
    except bill_svc.BillError as exc:
        _fail(exc)


@bills_router.get("", summary="List bills (newest first)")
def list_bills(branch_id: str | None = None, status: list[str] | None = Query(None),
               business_date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
               limit: int = Query(100, ge=1, le=500), db: Database = Depends(get_db),
               user: dict = Depends(need_any("bills.manage", "reports.view"))):
    branch_id = branch_filter(user, branch_id)
    return bill_svc.list_bills(db, branch_id=branch_id, statuses=status, business_date=business_date, limit=limit)


@bills_router.get("/unbilled/{branch_id}", summary="Orders that can still be billed")
def unbilled(branch_id: str, db: Database = Depends(get_db), user: dict = Depends(need("bills.manage"))):
    check_branch(user, branch_id)
    return bill_svc.unbilled_orders(db, branch_id)


def _bill_for(db, bill_no: str, user: dict) -> dict:
    try:
        bill = bill_svc.get_bill(db, bill_no)
    except bill_svc.BillError as exc:
        _fail(exc)
    check_branch(user, bill["branch_id"])
    return bill


@bills_router.get("/{bill_no}", summary="One bill with all amounts worked out")
def get_bill(bill_no: str, db: Database = Depends(get_db), user: dict = Depends(need_any("bills.manage", "reports.view"))):
    return _bill_for(db, bill_no, user)


@bills_router.get("/{bill_no}/receipt", response_class=PlainTextResponse, summary="Plain-text receipt")
def receipt(bill_no: str, db: Database = Depends(get_db), user: dict = Depends(need_any("bills.manage", "reports.view"))):
    return bill_svc.receipt_text(_bill_for(db, bill_no, user))


@bills_router.get("/{bill_no}/split", summary="Equal shares of what is left to pay (they add up exactly)")
def split(bill_no: str, parts: int = Query(..., ge=1, le=30), db: Database = Depends(get_db),
          user: dict = Depends(need("bills.manage"))):
    _bill_for(db, bill_no, user)
    try:
        return {"parts": parts, "amounts": bill_svc.split(db, bill_no, parts)}
    except bill_svc.BillError as exc:
        _fail(exc)


@bills_router.post("/{bill_no}/discount", summary="Add, change or remove a discount (before the first payment)")
def discount(bill_no: str, body: DiscountIn, db: Database = Depends(get_db), user: dict = Depends(need("bills.manage"))):
    _bill_for(db, bill_no, user)
    approved = None
    if body.kind.strip().lower() != "none":
        approved = approval(db, "discounts.approve", user, approver_username=body.approver_username,
                            approver_pin=body.approver_pin, approved_by=body.approved_by)
    try:
        return bill_svc.apply_discount(db, bill_no, kind=body.kind, value=body.value, reason=body.reason, approved_by=approved,
                                       manager_code=body.manager_code, by=actor(user, body.by))
    except bill_svc.BillError as exc:
        _fail(exc)


@bills_router.post("/{bill_no}/points", summary="Add a loyalty customer to the bill and use their points (docs/LOYALTY.md)")
def use_points(bill_no: str, body: PointsIn, db: Database = Depends(get_db), user: dict = Depends(need("bills.manage"))):
    bill = _bill_for(db, bill_no, user)
    by = actor(user, body.by)
    try:
        member = loyalty.find_member(db, body.phone)
        if member["phone"] not in [m["phone"] for m in loyalty.bill_members(db, bill)]:
            loyalty.link_bill(db, bill_no, member["phone"], by=by)
        return loyalty.use_on_bill(db, bill_no, member["phone"], body.points, by=by) if body.use else bill_svc.get_bill(db, bill_no)
    except (loyalty.LoyaltyError, bill_svc.BillError) as exc:
        _fail(exc)


@bills_router.delete("/{bill_no}/points", summary="Take the points staff used off the bill again (before the first payment)")
def remove_points(bill_no: str, db: Database = Depends(get_db), user: dict = Depends(need("bills.manage"))):
    _bill_for(db, bill_no, user)
    try:
        return loyalty.remove_from_bill(db, bill_no, by=actor(user, "staff"))
    except (loyalty.LoyaltyError, bill_svc.BillError) as exc:
        _fail(exc)


@bills_router.post("/{bill_no}/payments", summary="Take a payment (several payments = a split bill)")
def pay(bill_no: str, body: PaymentIn, db: Database = Depends(get_db), user: dict = Depends(need("payments.take"))):
    _bill_for(db, bill_no, user)
    try:
        return bill_svc.record_payment(db, bill_no, **{**body.model_dump(), "by": actor(user, body.by)})
    except (bill_svc.BillError, day_svc.DayError) as exc:
        _fail(exc)


@bills_router.post("/{bill_no}/void", summary="Void a bill (payments are refunded; its orders can be billed again)")
def void(bill_no: str, body: VoidIn, db: Database = Depends(get_db), user: dict = Depends(need("bills.manage"))):
    _bill_for(db, bill_no, user)
    approved = approval(db, "voids.approve", user, approver_username=body.approver_username, approver_pin=body.approver_pin,
                        approved_by=body.approved_by)
    try:
        return bill_svc.void_bill(db, bill_no, reason=body.reason, approved_by=approved, manager_code=body.manager_code,
                                  by=actor(user, body.by))
    except (bill_svc.BillError, day_svc.DayError) as exc:
        _fail(exc)


# ------------------------------------------------------------------ days
@days_router.post("/start", status_code=201, summary="Start Day: count the opening cash (one open day per branch)")
def start(body: StartIn, db: Database = Depends(get_db), user: dict = Depends(need_any("day.start", "day.manage"))):
    check_branch(user, branch_id_of(db, body.branch))
    try:
        return day_svc.start_day(db, branch=body.branch, opening_float=body.opening_float, by=actor(user, body.by))
    except day_svc.DayError as exc:
        _fail(exc)


@days_router.get("/current/{branch_id}", summary="The open day with running totals (expected cash hidden: blind count)")
def current(branch_id: str, db: Database = Depends(get_db), user: dict = Depends(need("day.manage"))):
    check_branch(user, branch_id)
    try:
        day = day_svc.require_open_day(db, branch_id)
    except day_svc.DayError as exc:
        _fail(exc)
    totals = day_svc.day_totals(db, day)
    totals.pop("expected_cash")
    return {**day, "totals": totals, "cash_moves": day_svc.cash_moves(db, day["day_no"]),
            "open_bills": day_svc.open_bills(db, branch_id)}


@days_router.post("/current/{branch_id}/cash-moves", status_code=201, summary="Cash put into or taken out of the drawer")
def cash_move(branch_id: str, body: CashMoveIn, db: Database = Depends(get_db), user: dict = Depends(need("day.manage"))):
    check_branch(user, branch_id)
    approved = None
    if body.kind.strip().upper() == "OUT":
        approved = approval(db, "cash_out.approve", user, approver_username=body.approver_username,
                            approver_pin=body.approver_pin, approved_by=body.approved_by)
    try:
        return day_svc.add_cash_move(db, branch_id=branch_id, kind=body.kind, amount=body.amount, reason=body.reason,
                                     approved_by=approved, manager_code=body.manager_code, by=actor(user, body.by))
    except day_svc.DayError as exc:
        _fail(exc)


@days_router.post("/current/{branch_id}/close", summary="Close Day with the counted cash (the server works out over/short)")
def close(branch_id: str, body: CloseIn, db: Database = Depends(get_db), user: dict = Depends(need("day.manage"))):
    check_branch(user, branch_id)
    try:
        return day_svc.close_day(db, branch_id=branch_id, **{**body.model_dump(), "by": actor(user, body.by)})
    except day_svc.DayError as exc:
        _fail(exc)


@days_router.get("", summary="Past days, newest first")
def list_days(branch_id: str | None = None, limit: int = Query(30, ge=1, le=200), db: Database = Depends(get_db),
              user: dict = Depends(need_any("day.manage", "reports.view"))):
    branch_id = branch_filter(user, branch_id)
    return day_svc.list_days(db, branch_id, limit)


@days_router.get("/{day_no}", summary="One day with its totals and count")
def get_day(day_no: str, db: Database = Depends(get_db), user: dict = Depends(need_any("day.manage", "reports.view"))):
    try:
        day = day_svc.get_day(db, day_no)
    except day_svc.DayError as exc:
        _fail(exc)
    check_branch(user, day["branch_id"])
    return day
