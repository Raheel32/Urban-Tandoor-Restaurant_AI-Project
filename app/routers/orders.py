"""
/orders - the staff / back-office API for real orders. All rules live in app/orders.py; this file only translates HTTP.

    POST /orders                         place an order (pickup, dine_in or delivery). Optional header Idempotency-Key.
    GET  /orders?branch_id=&status=&order_type=&business_date=      list (newest first)
    GET  /orders/{order_no}              one order, with its status history
    POST /orders/{order_no}/status       move it along: {"status": "CONFIRMED", "by": "Sana", "reason": "..."}

Who may call it (see app/routers/auth.py and docs/STAFF.md): a logged-in staff member (Authorization: Bearer <token>) whose role
has the right permission, or the back office with  X-Staff-Key: <STAFF_API_KEY>. Until the first staff account exists the
API is open (or needs only X-Staff-Key when STAFF_API_KEY is set), as in Phase 1.

    placing an order: orders.accept      status: CONFIRMED/REJECTED orders.accept, READY kitchen.update,
    reading: orders.view                         OUT_FOR_DELIVERY/COMPLETED orders.handover, CANCELLED orders.cancel
"""
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from pymongo.database import Database

from .. import orders as svc
from .. import staff as staff_svc
from ..db import get_db
from .auth import actor, branch_filter, branch_id_of, check_branch, check_permission, current_staff, need, need_any

router = APIRouter(prefix="/orders", tags=["Orders"], dependencies=[Depends(current_staff)])


class OrderItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    menu_id: str
    quantity: int = Field(1, ge=1, le=20)
    variant_id: str | None = None
    addon_ids: list[str] = Field(default_factory=list)
    notes: str | None = Field(None, max_length=200)


class OrderIn(BaseModel):
    """No prices here on purpose: they always come from the database."""
    model_config = ConfigDict(extra="forbid")
    branch: str = Field(..., description="Branch id or name, e.g. UTG-KHI-001 or PECHS")
    order_type: str = Field(..., description="pickup | dine_in | delivery")
    customer_name: str
    phone: str | None = Field(None, description="Pakistani mobile number; required for pickup and delivery")
    address: str | None = Field(None, description="Required for delivery")
    table_no: int | None = Field(None, description="Required for dine_in")
    note: str | None = Field(None, max_length=200)
    items: list[OrderItemIn] = Field(..., min_length=1)
    placed_by: str = Field("staff", max_length=60)


class StatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(..., description="CONFIRMED | READY | OUT_FOR_DELIVERY | COMPLETED | REJECTED | CANCELLED")
    by: str = Field("staff", max_length=60, description="Who did it (shown in the history)")
    reason: str | None = Field(None, max_length=200, description="Required for REJECTED and CANCELLED")
    phone_confirmed: bool = Field(False, description="Accepting a 📞 'call to confirm' order: you called the customer")


def _fail(exc: svc.OrderError):
    raise HTTPException(exc.status, str(exc))


@router.post("", status_code=201, summary="Place an order (prices and stock are checked by the server)")
def place_order(body: OrderIn, db: Database = Depends(get_db), user: dict = Depends(need("orders.accept")),
                idempotency_key: str | None = Header(None, max_length=100,
                                                     description="Send the same key again to get the same order back")):
    check_branch(user, branch_id_of(db, body.branch))
    details = body.model_dump(exclude={"placed_by"})
    details["items"] = [i.model_dump() for i in body.items]
    try:
        return svc.create_order(db, source="api", by=actor(user, body.placed_by),
                                client_key=f"api:{idempotency_key}" if idempotency_key else None, **details)
    except svc.OrderError as exc:
        _fail(exc)


@router.get("", summary="List orders (newest first)")
def list_orders(branch_id: str | None = None,
                status: list[str] | None = Query(None, description="Repeat to filter on several, e.g. ?status=PENDING&status=CONFIRMED"),
                order_type: str | None = None, business_date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                limit: int = Query(100, ge=1, le=500), db: Database = Depends(get_db),
                user: dict = Depends(need("orders.view"))):
    branch_id = branch_filter(user, branch_id)
    return svc.list_orders(db, branch_id=branch_id, statuses=status, order_type=order_type,
                           business_date=business_date, limit=limit)


@router.get("/{order_no}", summary="One order with its status history")
def get_order(order_no: str, db: Database = Depends(get_db), user: dict = Depends(need("orders.view"))):
    try:
        order = svc.get_order(db, order_no)
    except svc.OrderError as exc:
        _fail(exc)
    check_branch(user, order["branch_id"])
    return order


@router.post("/{order_no}/transfer-received", summary="The customer's online transfer arrived (needed before the food leaves)")
def transfer_received(order_no: str, db: Database = Depends(get_db),
                      user: dict = Depends(need_any("bills.manage", "orders.handover"))):
    try:
        check_branch(user, svc.get_order(db, order_no)["branch_id"])
        return svc.confirm_transfer(db, order_no, by=actor(user, None))
    except svc.OrderError as exc:
        _fail(exc)


@router.post("/{order_no}/status", summary="Accept, mark ready, send out, complete, reject or cancel an order")
def change_status(order_no: str, body: StatusIn, db: Database = Depends(get_db), user: dict = Depends(current_staff)):
    new = body.status.strip().upper()
    try:
        order = svc.get_order(db, order_no)
        check_permission(db, user, staff_svc.order_status_permission(order["status"], new), order["branch_id"])
        return svc.change_status(db, order_no, new, by=actor(user, body.by), reason=body.reason,
                                 phone_confirmed=body.phone_confirmed)
    except svc.OrderError as exc:
        _fail(exc)
