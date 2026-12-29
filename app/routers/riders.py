"""/rider - the API behind the riders' phone screen (web/src/rider). See docs/RIDERS.md.

    POST /rider/login    {"who": phone number or name, "pin"} -> {"token", "rider"}      POST /rider/logout
    GET  /rider/board    ready orders, my orders, today's deliveries, the cash I hold (the screen asks every 15 seconds)
    POST /rider/orders/{no}/take | release | start | deliver      deliver: {"took": "cash" | "card" | "online"}
"""
from typing import Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from pymongo.database import Database

from .. import abuse, config, riders
from ..db import get_db
from .chat import client_ip

router = APIRouter(prefix="/rider", tags=["Riders"])


def run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except riders.RiderError as exc:
        raise HTTPException(exc.status, str(exc))
    except abuse.LimitReached as exc:
        raise HTTPException(429, str(exc))


def current(authorization: str | None = Header(None), db: Database = Depends(get_db)) -> dict:
    scheme, _, token = (authorization or "").partition(" ")
    rider = riders.for_token(db, token.strip()) if scheme.lower() == "bearer" else None
    if rider is None:
        raise HTTPException(401, "Dobara login karein.", headers={"WWW-Authenticate": "Bearer"})
    return rider


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    who: str = Field(min_length=2, max_length=60, description="Phone number or name")
    pin: str = Field(min_length=1, max_length=12)


class DeliverIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    took: Literal["cash", "card", "online"] | None = None


@router.post("/login", summary="A rider logs in with their phone number or name, and PIN")
def login(body: LoginIn, request: Request, db: Database = Depends(get_db)):
    run(abuse.take_ip_try, db, ip=client_ip(request), kind="login", per_hour=config.CUSTOMER_LOGIN_TRIES_PER_IP_HOUR)
    return run(riders.login, db, body.who, body.pin)


@router.post("/logout", summary="Log out on this phone")
def logout(authorization: str | None = Header(None), db: Database = Depends(get_db)):
    riders.logout(db, (authorization or "").partition(" ")[2].strip())
    return {"logged_out": True}


@router.get("/board", summary="Everything on the rider's screen")
def board(rider: dict = Depends(current), db: Database = Depends(get_db)):
    return riders.board(db, rider)


@router.post("/orders/{order_no}/take", summary="Take a ready order nobody has yet")
def take(order_no: str, rider: dict = Depends(current), db: Database = Depends(get_db)):
    run(riders.take, db, rider, order_no)
    return riders.board(db, rider)


@router.post("/orders/{order_no}/release", summary="Give it back (before leaving)")
def release(order_no: str, rider: dict = Depends(current), db: Database = Depends(get_db)):
    run(riders.release, db, rider, order_no)
    return riders.board(db, rider)


@router.post("/orders/{order_no}/start", summary="Left the restaurant with it")
def start(order_no: str, rider: dict = Depends(current), db: Database = Depends(get_db)):
    run(riders.start, db, rider, order_no)
    return riders.board(db, rider)


@router.post("/orders/{order_no}/deliver", summary="Delivered; took = what the customer paid with")
def deliver(order_no: str, body: DeliverIn, rider: dict = Depends(current), db: Database = Depends(get_db)):
    run(riders.deliver, db, rider, order_no, body.took)
    return riders.board(db, rider)
