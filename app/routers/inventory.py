"""
Inventory and purchasing API. The rules live in app/inventory.py; this file only checks who may call what.

    GET  /inventory/{branch_id}                          stock: ?category= &status=OK|REORDER|OUT &search=   (inventory.view)
    GET  /inventory/{branch_id}/dishes                   dishes sold out or low because of stock
    GET  /inventory/{branch_id}/movements                ?ingredient_id= &type= &date_from= &date_to=
    POST /inventory/{branch_id}/wastage                  {"ingredient_id", "qty", "reason", "detail"}     (inventory.waste)
    POST /inventory/{branch_id}/adjustments              {"ingredient_id", "change", "reason", "detail"}  (inventory.waste)
    GET  /inventory/{branch_id}/deliveries
    POST /inventory/{branch_id}/deliveries               {"supplier_id", "lines": [{"ingredient_id","qty","unit_cost"}]}
                                                                                                         (inventory.receive)
    POST /stock-counts                                   {"branch", "category"}                           (inventory.count)
    GET  /stock-counts?branch_id=    GET /stock-counts/{no}   (expected amounts only for inventory.approve)
    PUT  /stock-counts/{no}/lines                        {"counts": {"ING001": 12.5}}
    POST /stock-counts/{no}/finish                       + approval                                       (inventory.approve)
    POST /stock-counts/{no}/cancel

    GET  /purchase-orders/suggestions/{branch_id}                                                         (inventory.view)
    POST /purchase-orders                                {"branch", "supplier_id", "lines"}               (purchasing.manage)
    POST /purchase-orders/from-suggestions               {"branch"}
    GET  /purchase-orders?branch_id=&status=    GET /purchase-orders/{no}    GET /purchase-orders/{no}/text
    PATCH /purchase-orders/{no}                          {"lines", "note"}   (drafts only)
    POST /purchase-orders/{no}/approve                   + approval                                       (purchasing.approve)
    POST /purchase-orders/{no}/send | /close {"reason"}                                                   (purchasing.manage)
    POST /purchase-orders/{no}/receive                   {"lines": [{"ingredient_id","qty","unit_cost"}]} (inventory.receive)

Approval (big wastage/corrections, stock-count results, purchase orders): be logged in as someone with the approval
permission, or send "approver_username" + "approver_pin" of such a person. Before staff logins exist: "approved_by".
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field
from pymongo.database import Database

from .. import inventory as svc
from .. import staff as staff_svc
from ..db import get_db
from .auth import actor, approval, branch_filter, branch_id_of, check_branch, current_staff, need

router = APIRouter(prefix="/inventory", tags=["Inventory"], dependencies=[Depends(current_staff)])
counts_router = APIRouter(prefix="/stock-counts", tags=["Stock counts"], dependencies=[Depends(current_staff)])
po_router = APIRouter(prefix="/purchase-orders", tags=["Purchase orders"], dependencies=[Depends(current_staff)])


def _fail(exc: svc.InventoryError):
    raise HTTPException(exc.status, str(exc))


class ApprovalFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved_by: str | None = Field(None, max_length=60, description="Only before staff logins exist")
    approver_username: str | None = Field(None, max_length=30)
    approver_pin: str | None = Field(None, max_length=64)


class WasteIn(ApprovalFields):
    ingredient_id: str
    qty: float = Field(..., gt=0)
    reason: str
    detail: str | None = Field(None, max_length=120)


class AdjustIn(ApprovalFields):
    ingredient_id: str
    change: float = Field(..., description="+ adds stock, - removes it")
    reason: str
    detail: str | None = Field(None, max_length=120)


class LineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ingredient_id: str
    qty: float = Field(..., gt=0)
    unit_cost: float | None = Field(None, ge=0, description="Empty = the current stock price")


class DeliveryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    supplier_id: str | None = None
    lines: list[LineIn]
    note: str | None = Field(None, max_length=200)


class CountStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    branch: str
    category: str | None = None


class CountLines(BaseModel):
    model_config = ConfigDict(extra="forbid")
    counts: dict[str, float | None]


class POIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    branch: str
    supplier_id: str
    lines: list[LineIn]
    note: str | None = Field(None, max_length=200)


class POUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lines: list[LineIn]
    note: str | None = Field(None, max_length=200)


class BranchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    branch: str


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(..., max_length=200)


class ReceiveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lines: list[LineIn]
    note: str | None = Field(None, max_length=200)


def optional_approval(db, permission: str, user: dict, body: ApprovalFields):
    """For wastage/corrections, which only need a manager when they are big (the service decides). Returns whatever
    approval we can show without asking: the caller's own, a manager's username + PIN, or (before logins) a typed name."""
    if not staff_svc.logins_on(db):
        return body.approved_by
    if staff_svc.can(db, user, permission) or body.approver_username:
        return approval(db, permission, user, approver_username=body.approver_username, approver_pin=body.approver_pin,
                        approved_by=body.approved_by)
    return None


def _lines(lines: list) -> list:
    return [ln.model_dump() for ln in lines]


# ---------------------------------------------------------------- stock
@router.get("/{branch_id}", summary="Stock at one branch (OUT first, then low)")
def stock(branch_id: str, category: str | None = None, status: str | None = Query(None, pattern="^(OK|REORDER|OUT)$"),
          search: str | None = None, user: dict = Depends(need("inventory.view")), db: Database = Depends(get_db)):
    check_branch(user, branch_id)
    return svc.stock_view(db, branch_id, category=category, status=status, search=search)


@router.get("/{branch_id}/dishes", summary="Dishes sold out or nearly sold out because of stock")
def dishes(branch_id: str, user: dict = Depends(need("inventory.view")), db: Database = Depends(get_db)):
    check_branch(user, branch_id)
    return svc.affected_dishes(db, branch_id)


@router.get("/{branch_id}/movements", summary="Stock history (newest first)")
def movements(branch_id: str, ingredient_id: str | None = None, type: str | None = None,
              date_from: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
              date_to: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"), limit: int = Query(200, ge=1, le=2000),
              user: dict = Depends(need("inventory.view")), db: Database = Depends(get_db)):
    check_branch(user, branch_id)
    return svc.list_movements(db, branch_id, ingredient_id=ingredient_id, kind=type, date_from=date_from, date_to=date_to,
                              limit=limit)


@router.post("/{branch_id}/wastage", status_code=201, summary="Record wastage (big amounts need a manager)")
def wastage(branch_id: str, body: WasteIn, user: dict = Depends(need("inventory.waste")), db: Database = Depends(get_db)):
    check_branch(user, branch_id)
    try:
        return svc.record_wastage(db, branch=branch_id, ingredient_id=body.ingredient_id, quantity=body.qty,
                                  reason=body.reason, detail=body.detail, by=actor(user),
                                  approved_by=optional_approval(db, "inventory.approve", user, body))
    except svc.InventoryError as exc:
        _fail(exc)


@router.post("/{branch_id}/adjustments", status_code=201, summary="Correct stock up or down with a reason")
def adjust(branch_id: str, body: AdjustIn, user: dict = Depends(need("inventory.waste")), db: Database = Depends(get_db)):
    check_branch(user, branch_id)
    try:
        return svc.adjust_stock(db, branch=branch_id, ingredient_id=body.ingredient_id, change=body.change,
                                reason=body.reason, detail=body.detail, by=actor(user),
                                approved_by=optional_approval(db, "inventory.approve", user, body))
    except svc.InventoryError as exc:
        _fail(exc)


@router.get("/{branch_id}/deliveries", summary="Deliveries received (newest first)")
def deliveries(branch_id: str, user: dict = Depends(need("inventory.view")), db: Database = Depends(get_db)):
    check_branch(user, branch_id)
    return svc.list_deliveries(db, branch_id)


@router.post("/{branch_id}/deliveries", status_code=201, summary="Book a delivery that came without a purchase order")
def deliver(branch_id: str, body: DeliveryIn, user: dict = Depends(need("inventory.receive")), db: Database = Depends(get_db)):
    check_branch(user, branch_id)
    try:
        return svc.receive_delivery(db, branch=branch_id, lines=_lines(body.lines), supplier_id=body.supplier_id,
                                    note=body.note, by=actor(user))
    except svc.InventoryError as exc:
        _fail(exc)


# ---------------------------------------------------------------- stock counts
def _count_for(db, count_no: str, user: dict) -> dict:
    try:
        count = svc.get_count(db, count_no)
    except svc.InventoryError as exc:
        _fail(exc)
    check_branch(user, count["branch_id"])
    return count


@counts_router.post("", status_code=201, summary="Start a stock count (one open count per branch)")
def start_count(body: CountStart, user: dict = Depends(need("inventory.count")), db: Database = Depends(get_db)):
    check_branch(user, branch_id_of(db, body.branch))
    try:
        return svc.start_count(db, branch=body.branch, category=body.category, by=actor(user))
    except svc.InventoryError as exc:
        _fail(exc)


@counts_router.get("", summary="Recent stock counts")
def list_counts(branch_id: str | None = None, user: dict = Depends(need("inventory.count")), db: Database = Depends(get_db)):
    branch_id = branch_filter(user, branch_id)
    if not branch_id:
        raise HTTPException(422, "Choose a branch: add ?branch_id=")
    return svc.list_counts(db, branch_id)


@counts_router.get("/{count_no}", summary="One count (expected amounts are shown only to people who approve counts)")
def get_count(count_no: str, user: dict = Depends(need("inventory.count")), db: Database = Depends(get_db)):
    count = _count_for(db, count_no, user)
    if staff_svc.can(db, user, "inventory.approve"):
        return svc.get_count(db, count["count_no"], with_expected=True)
    return count


@counts_router.put("/{count_no}/lines", summary="Enter counted amounts (call as often as you like)")
def enter(count_no: str, body: CountLines, user: dict = Depends(need("inventory.count")), db: Database = Depends(get_db)):
    _count_for(db, count_no, user)
    try:
        return svc.enter_counts(db, count_no, body.counts, by=actor(user))
    except svc.InventoryError as exc:
        _fail(exc)


@counts_router.post("/{count_no}/finish", summary="Approve the count: stock is set to the counted amounts")
def finish(count_no: str, body: ApprovalFields, user: dict = Depends(need("inventory.count")), db: Database = Depends(get_db)):
    _count_for(db, count_no, user)
    approved = approval(db, "inventory.approve", user, approver_username=body.approver_username,
                        approver_pin=body.approver_pin, approved_by=body.approved_by)
    try:
        return svc.finish_count(db, count_no, approved_by=approved, by=actor(user))
    except svc.InventoryError as exc:
        _fail(exc)


@counts_router.post("/{count_no}/cancel", summary="Cancel a count (stock is not changed)")
def cancel(count_no: str, user: dict = Depends(need("inventory.count")), db: Database = Depends(get_db)):
    _count_for(db, count_no, user)
    try:
        return svc.cancel_count(db, count_no, by=actor(user))
    except svc.InventoryError as exc:
        _fail(exc)


# ---------------------------------------------------------------- purchase orders
def _po_for(db, po_no: str, user: dict) -> dict:
    try:
        po = svc.get_po(db, po_no)
    except svc.InventoryError as exc:
        _fail(exc)
    check_branch(user, po["branch_id"])
    return po


@po_router.get("/suggestions/{branch_id}", summary="What to order: low items grouped by supplier")
def suggest(branch_id: str, user: dict = Depends(need("inventory.view")), db: Database = Depends(get_db)):
    check_branch(user, branch_id)
    return svc.suggestions(db, branch_id)


@po_router.post("", status_code=201, summary="Make a draft purchase order")
def create(body: POIn, user: dict = Depends(need("purchasing.manage")), db: Database = Depends(get_db)):
    check_branch(user, branch_id_of(db, body.branch))
    try:
        return svc.create_po(db, branch=body.branch, supplier_id=body.supplier_id, lines=_lines(body.lines), note=body.note,
                             by=actor(user))
    except svc.InventoryError as exc:
        _fail(exc)


@po_router.post("/from-suggestions", status_code=201, summary="One draft per supplier with everything that is low")
def from_suggestions(body: BranchIn, user: dict = Depends(need("purchasing.manage")), db: Database = Depends(get_db)):
    check_branch(user, branch_id_of(db, body.branch))
    try:
        return svc.create_pos_from_suggestions(db, branch=body.branch, by=actor(user))
    except svc.InventoryError as exc:
        _fail(exc)


@po_router.get("", summary="Purchase orders (newest first)")
def list_pos(branch_id: str | None = None, status: list[str] | None = Query(None), user: dict = Depends(need("inventory.view")),
             db: Database = Depends(get_db)):
    return svc.list_pos(db, branch_filter(user, branch_id), status)


@po_router.get("/{po_no}", summary="One purchase order")
def get_po(po_no: str, user: dict = Depends(need("inventory.view")), db: Database = Depends(get_db)):
    return _po_for(db, po_no, user)


@po_router.get("/{po_no}/text", response_class=PlainTextResponse, summary="The order as text for WhatsApp / email")
def po_text(po_no: str, user: dict = Depends(need("inventory.view")), db: Database = Depends(get_db)):
    return svc.po_text(_po_for(db, po_no, user))


@po_router.patch("/{po_no}", summary="Change a draft's lines")
def update(po_no: str, body: POUpdate, user: dict = Depends(need("purchasing.manage")), db: Database = Depends(get_db)):
    _po_for(db, po_no, user)
    try:
        return svc.update_po_lines(db, po_no, lines=_lines(body.lines), note=body.note, by=actor(user))
    except svc.InventoryError as exc:
        _fail(exc)


@po_router.post("/{po_no}/approve", summary="Approve a draft (manager)")
def approve(po_no: str, body: ApprovalFields, user: dict = Depends(need("purchasing.manage")), db: Database = Depends(get_db)):
    _po_for(db, po_no, user)
    approved = approval(db, "purchasing.approve", user, approver_username=body.approver_username,
                        approver_pin=body.approver_pin, approved_by=body.approved_by)
    try:
        return svc.approve_po(db, po_no, approved_by=approved, by=actor(user))
    except svc.InventoryError as exc:
        _fail(exc)


@po_router.post("/{po_no}/send", summary="Mark as sent to the supplier")
def send(po_no: str, user: dict = Depends(need("purchasing.manage")), db: Database = Depends(get_db)):
    _po_for(db, po_no, user)
    try:
        return svc.send_po(db, po_no, by=actor(user))
    except svc.InventoryError as exc:
        _fail(exc)


@po_router.post("/{po_no}/receive", summary="Book what arrived (partial deliveries are fine)")
def receive(po_no: str, body: ReceiveIn, user: dict = Depends(need("inventory.receive")), db: Database = Depends(get_db)):
    _po_for(db, po_no, user)
    try:
        return svc.receive_po(db, po_no, lines=_lines(body.lines), note=body.note, by=actor(user))
    except svc.InventoryError as exc:
        _fail(exc)


@po_router.post("/{po_no}/close", summary="Cancel (nothing received) or close (the rest is not coming)")
def close(po_no: str, body: ReasonIn, user: dict = Depends(need("purchasing.manage")), db: Database = Depends(get_db)):
    _po_for(db, po_no, user)
    try:
        return svc.close_po(db, po_no, reason=body.reason, by=actor(user))
    except svc.InventoryError as exc:
        _fail(exc)
