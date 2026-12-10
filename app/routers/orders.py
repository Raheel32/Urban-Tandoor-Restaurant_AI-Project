"""
/orders - the staff / back-office API for real orders. All rules live in app/orders.py; this file only translates HTTP.

    POST /orders                         place an order (pickup, dine_in or delivery). Optional header Idempotency-Key.
    GET  /orders?branch_id=&status=&order_type=&business_date=      list (newest first)
    GET  /orders/{order_no}              one order, with its status history
    POST /orders/{order_no}/status       move it along: {"status": "CONFIRMED", "by": "Sana", "reason": "..."}

If STAFF_API_KEY is set in .env, every request must send the header  X-Staff-Key: <that key>.
"""
import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from pymongo.database import Database

from .. import config
from .. import orders as svc
from ..db import get_db


def require_staff_key(x_staff_key: str | None = Header(None, description="Needed when STAFF_API_KEY is set")):
    expected = config.STAFF_API_KEY
    if expected and not hmac.compare_digest((x_staff_key or "").encode(), expected.encode()):
        raise HTTPException(401, "Missing or wrong X-Staff-Key header")


router = APIRouter(prefix="/orders", tags=["Orders"], dependencies=[Depends(require_staff_key)])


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


def _fail(exc: svc.OrderError):
    raise HTTPException(exc.status, str(exc))


@router.post("", status_code=201, summary="Place an order (prices and stock are checked by the server)")
def place_order(body: OrderIn, db: Database = Depends(get_db),
                idempotency_key: str | None = Header(None, max_length=100,
                                                     description="Send the same key again to get the same order back")):
    details = body.model_dump(exclude={"placed_by"})
    details["items"] = [i.model_dump() for i in body.items]
    try:
        return svc.create_order(db, source="api", by=body.placed_by,
                                client_key=f"api:{idempotency_key}" if idempotency_key else None, **details)
    except svc.OrderError as exc:
        _fail(exc)


@router.get("", summary="List orders (newest first)")
def list_orders(branch_id: str | None = None,
                status: list[str] | None = Query(None, description="Repeat to filter on several, e.g. ?status=PENDING&status=CONFIRMED"),
                order_type: str | None = None, business_date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                limit: int = Query(100, ge=1, le=500), db: Database = Depends(get_db)):
    return svc.list_orders(db, branch_id=branch_id, statuses=status, order_type=order_type,
                           business_date=business_date, limit=limit)


@router.get("/{order_no}", summary="One order with its status history")
def get_order(order_no: str, db: Database = Depends(get_db)):
    try:
        return svc.get_order(db, order_no)
    except svc.OrderError as exc:
        _fail(exc)


@router.post("/{order_no}/status", summary="Accept, mark ready, send out, complete, reject or cancel an order")
def change_status(order_no: str, body: StatusIn, db: Database = Depends(get_db)):
    try:
        return svc.change_status(db, order_no, body.status.strip().upper(), by=body.by, reason=body.reason)
    except svc.OrderError as exc:
        _fail(exc)
