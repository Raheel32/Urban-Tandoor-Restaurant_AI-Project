"""
/customers - customer app accounts, for STAFF (permission customers.manage). The rules live in app/customers.py.

    GET    /customers?q=0300                    accounts (newest first) with their full number; q = part of a name or number
    POST   /customers/{phone}/reset-pin         -> {"temporary_pin": "583920"}  read it out to the customer on the phone
    DELETE /customers/{phone}                   delete the account (when the customer asks by phone)

Only reset a PIN after CALLING the number on the account: that call is what proves the person owns it.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from pymongo.database import Database

from .. import customers as svc
from ..db import get_db
from .auth import actor, need

router = APIRouter(prefix="/customers", tags=["Customer accounts (staff)"])


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except svc.CustomerError as exc:
        raise HTTPException(exc.status, str(exc))


@router.get("", summary="Customer app accounts")
def list_accounts(q: str | None = Query(None, max_length=40), limit: int = Query(50, ge=1, le=200),
                  _: dict = Depends(need("customers.manage")), db: Database = Depends(get_db)):
    return svc.list_accounts(db, q, limit)


@router.post("/{phone}/reset-pin", summary="Give the customer a new 6-digit PIN (after calling them)")
def reset_pin(phone: str, user: dict = Depends(need("customers.manage")), db: Database = Depends(get_db)):
    pin = _run(svc.staff_reset_pin, db, phone, by=actor(user))
    return {"phone": svc.phone_of(phone), "temporary_pin": pin,
            "say": "Read this PIN to the customer. They can change it in the app (Account > Change PIN)."}


@router.delete("/{phone}", summary="Delete a customer's account")
def delete(phone: str, user: dict = Depends(need("customers.manage")), db: Database = Depends(get_db)):
    _run(svc.staff_delete, db, phone, by=actor(user))
    return {"deleted": True}
