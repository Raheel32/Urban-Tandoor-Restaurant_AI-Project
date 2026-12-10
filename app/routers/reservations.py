"""
/tables and /reservations - the staff / back-office API for tables and bookings. All rules live in app/reservations.py.

    GET   /tables?branch_id=UTG-KHI-001          the tables of a branch
    GET   /tables/floor/{branch_id}              every table right now: occupied / reserved / free (+ who and what)
    GET   /tables/options?branch=&party_size=&date=&time=   free tables of the best-fitting size (for staff to pick)
    PATCH /tables/{table_id}                     change seats, label, area, or take a table out of use
    GET   /reservations/availability?branch=&date=&time=&party_size=      is there a table? if not, nearby times
    POST  /reservations                          book (optional header Idempotency-Key)
    POST  /reservations/walk-in                  seat guests without a booking now
    GET   /reservations?branch_id=&date=&status=                          list (by start time)
    GET   /reservations/{reservation_no}         one booking with its history
    POST  /reservations/{reservation_no}/status  {"status": "SEATED" | "COMPLETED" | "NO_SHOW" | "CANCELLED", "by", "reason"}
    POST  /reservations/expire-no-shows          mark late bookings as no-show now (it also happens on every read)

Same X-Staff-Key rule as /orders.
"""
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from pymongo.database import Database

from .. import reservations as svc
from ..db import get_db
from .orders import require_staff_key

tables_router = APIRouter(prefix="/tables", tags=["Tables"], dependencies=[Depends(require_staff_key)])
router = APIRouter(prefix="/reservations", tags=["Reservations"], dependencies=[Depends(require_staff_key)])


def _fail(exc: svc.ReservationError):
    detail = {"message": str(exc), "alternatives": exc.alternatives} if exc.alternatives else str(exc)
    raise HTTPException(exc.status, detail)


class TableUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seats: int | None = Field(None, ge=1, le=30)
    label: str | None = Field(None, max_length=40)
    area: str | None = Field(None, max_length=40)
    active: bool | None = None


class BookingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    branch: str = Field(..., description="Branch id or name, e.g. PECHS")
    date: str = Field(..., description="YYYY-MM-DD, 'today' or 'tomorrow'")
    time: str = Field(..., description="19:30 or 7:30 pm (bookings start every RES_SLOT_MINUTES)")
    party_size: int = Field(..., ge=1)
    guest_name: str
    phone: str = Field(..., description="Pakistani mobile number")
    note: str | None = Field(None, max_length=200)
    table_nos: list[int] | None = Field(None, description="Leave empty to let the system choose")
    booked_by: str = Field("staff", max_length=60)


class WalkInIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    branch: str
    party_size: int = Field(..., ge=1)
    guest_name: str | None = None
    phone: str | None = None
    note: str | None = Field(None, max_length=200)
    table_nos: list[int] | None = None
    seated_by: str = Field("staff", max_length=60)


class StatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: str = Field(..., description="SEATED | COMPLETED | NO_SHOW | CANCELLED")
    by: str = Field("staff", max_length=60)
    reason: str | None = Field(None, max_length=200, description="Required for CANCELLED")


# ------------------------------------------------------------------ tables
@tables_router.get("", summary="The tables of a branch")
def list_tables(branch_id: str, db: Database = Depends(get_db)):
    return svc.list_tables(db, branch_id)


@tables_router.get("/floor/{branch_id}", summary="Every table right now: occupied, reserved soon, free or not in use")
def floor(branch_id: str, db: Database = Depends(get_db)):
    return svc.floor(db, branch_id)


@tables_router.get("/options", summary="Free tables that suit a party (best-fitting size), now or at a booking time")
def table_options(branch: str, party_size: int = Query(..., ge=1), date: str | None = None, time: str | None = None,
                  db: Database = Depends(get_db)):
    """Leave date and time empty for "right now" (walk-ins)."""
    try:
        return svc.table_options(db, branch=branch, party_size=party_size, date=date, time=time)
    except svc.ReservationError as exc:
        _fail(exc)


@tables_router.patch("/{table_id}", summary="Change seats, label or area, or take a table out of use")
def update_table(table_id: str, body: TableUpdate, db: Database = Depends(get_db)):
    try:
        return svc.update_table(db, table_id, **body.model_dump())
    except svc.ReservationError as exc:
        _fail(exc)


# ------------------------------------------------------------------ reservations (fixed paths before /{reservation_no})
@router.get("/availability", summary="Is a table free? If not, which nearby times are")
def availability(branch: str, date: str, time: str, party_size: int = Query(..., ge=1), db: Database = Depends(get_db)):
    try:
        return svc.availability(db, branch=branch, date=date, time=time, party_size=party_size, staff=True)
    except svc.ReservationError as exc:
        _fail(exc)


@router.post("/expire-no-shows", summary="Mark bookings later than the grace period as no-show")
def expire(db: Database = Depends(get_db)):
    return {"expired": svc.expire_no_shows(db)}


@router.post("/walk-in", status_code=201, summary="Seat guests without a booking now")
def walk_in(body: WalkInIn, db: Database = Depends(get_db)):
    try:
        return svc.seat_walk_in(db, by=body.seated_by, **body.model_dump(exclude={"seated_by"}))
    except svc.ReservationError as exc:
        _fail(exc)


@router.post("", status_code=201, summary="Book a table")
def create(body: BookingIn, db: Database = Depends(get_db),
           idempotency_key: str | None = Header(None, max_length=100)):
    try:
        return svc.create_reservation(db, source="api", by=body.booked_by, staff=True,
                                      client_key=f"api:{idempotency_key}" if idempotency_key else None,
                                      **body.model_dump(exclude={"booked_by"}))
    except svc.ReservationError as exc:
        _fail(exc)


@router.get("", summary="List bookings (by start time)")
def list_reservations(branch_id: str | None = None, date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                      status: list[str] | None = Query(None), limit: int = Query(200, ge=1, le=500),
                      db: Database = Depends(get_db)):
    svc.expire_no_shows(db, branch_id=branch_id)
    return svc.list_reservations(db, branch_id=branch_id, date=date, statuses=status, limit=limit)


@router.get("/{reservation_no}", summary="One booking with its history")
def get_reservation(reservation_no: str, db: Database = Depends(get_db)):
    try:
        return svc.get_reservation(db, reservation_no)
    except svc.ReservationError as exc:
        _fail(exc)


@router.post("/{reservation_no}/status", summary="Seat, clear (complete), mark no-show or cancel a booking")
def change_status(reservation_no: str, body: StatusIn, db: Database = Depends(get_db)):
    try:
        return svc.change_status(db, reservation_no, body.status.strip().upper(), by=body.by, reason=body.reason)
    except svc.ReservationError as exc:
        _fail(exc)
