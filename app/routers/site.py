"""
/site - what the public website (site/) can DO, next to the public reading in /chat (menu, deals, branches).

    GET  /site/tables?branch=&date=&guests=   the start times with a free table that day
    GET  /site/table-map?branch=&date=&time=&guests=   every table at that time: free, taken, too small ... (to pick one)
    POST /site/bookings                       book a table: {branch, date, time, guests, name, phone, key}
    POST /site/track                          {order_no, phone} -> the order's live steps (POST: a phone number must not be
                                              in a web address, where it would end up in history and server logs)

Nobody is logged in on the website, so these are limited per internet address (SITE_* in app/config.py), on top of the
normal booking rules (bookings per phone, no-shows, opening hours: app/reservations.py). The rules themselves are not here.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from pymongo.database import Database

from .. import abuse, config
from .. import reservations as svc
from ..db import get_db
from chatbot.webchat import ChatService
from .chat import client_ip, no_ai_service, run

router = APIRouter(prefix="/site", tags=["Website"])


class BookingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    branch: str = Field(..., max_length=60)
    date: str = Field(..., max_length=10, description="2026-12-31")
    time: str = Field(..., max_length=8, description="20:30")
    guests: int = Field(..., ge=1, le=100)
    table_no: int | None = Field(None, ge=1, le=500, description="Picked on the map; empty = any free table")
    name: str = Field(..., max_length=80)
    phone: str = Field(..., max_length=20)
    key: str = Field(..., min_length=16, max_length=64, description="Random, made once per form: pressing twice books once")


class TrackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_no: str = Field(..., max_length=30, description="ORD-2026-000012, or just 12")
    phone: str = Field(..., max_length=20, description="The number the order was placed with")


def _bookings_on() -> None:
    if not config.RESERVATIONS_ENABLED:
        raise HTTPException(403, "Online booking is switched off. Please call the restaurant.")


@router.get("/tables", summary="Start times with a free table on this day")
def tables(branch: str, date: str, guests: int = Query(..., ge=1, le=100), db: Database = Depends(get_db)):
    _bookings_on()
    try:
        return svc.free_times(db, branch=branch, date=date, party_size=guests)
    except svc.ReservationError as exc:
        raise HTTPException(exc.status, str(exc))


@router.get("/table-map", summary="Every table at one time, for the guest who wants to choose")
def table_map(branch: str, date: str, time: str, guests: int = Query(..., ge=1, le=100), db: Database = Depends(get_db)):
    _bookings_on()
    try:
        return svc.table_map(db, branch=branch, date=date, time=time, party_size=guests)
    except svc.ReservationError as exc:
        raise HTTPException(exc.status, str(exc))


@router.post("/bookings", status_code=201, summary="Book a table from the website")
def book(body: BookingIn, request: Request, db: Database = Depends(get_db)):
    _bookings_on()
    key, picked = f"site:{body.key}", [body.table_no] if body.table_no else None
    try:
        if not db[svc.RESERVATIONS].find_one({"client_key": key}, {"_id": 1}):      # the same form sent again is not a new try
            svc.prepare_booking(db, branch=body.branch, date=body.date, time=body.time, party_size=body.guests,
                                guest_name=body.name, phone=body.phone, table_nos=picked)      # a typing mistake is not counted either
            abuse.take_ip_try(db, ip=client_ip(request), kind="booking", per_day=config.SITE_BOOKINGS_PER_IP_DAY)
        res = svc.create_reservation(db, source="website", by="guest (website)", client_key=key, branch=body.branch,
                                     date=body.date, time=body.time, party_size=body.guests, guest_name=body.name,
                                     phone=body.phone, table_nos=picked)
    except svc.ReservationError as exc:
        raise HTTPException(exc.status, str(exc))
    except abuse.LimitReached as exc:
        raise HTTPException(429, str(exc))
    return svc.customer_view(res)


@router.post("/track", summary="Follow an order with its number and phone number")
def track(body: TrackIn, request: Request, chat: ChatService = Depends(no_ai_service), db: Database = Depends(get_db)):
    ip, limit = client_ip(request), config.SITE_TRACK_TRIES_PER_IP_HOUR
    run(abuse.check_ip_tries, db, ip=ip, kind="track", per_hour=limit)
    try:
        return run(chat.track, body.order_no, body.phone)
    except HTTPException as exc:
        if exc.status_code == 404:                         # only wrong pairs count: the page asks again every few seconds
            run(abuse.take_ip_try, db, ip=ip, kind="track", per_hour=limit)
        raise
