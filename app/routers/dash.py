"""
The addresses of the staff dashboard (staff/, docs/STAFF_DASHBOARD.md). Everybody logs in first with POST /auth/login.

    GET  /dash                              who am I, my branches, my permissions, and the choices for the forms
    POST /dash/{branch_id}/pulse            the top bar, the menu's small numbers and what is NEW since last time (sounds)
    GET  /dash/{branch_id}/screen/{name}    what a screen shows     (app/dashboard/screens.py)
    POST /dash/{branch_id}/do/{name}        what a button does      (app/dashboard/actions.py)

Every request checks again: is this person logged in, may they work at this branch, does their role allow it, and has a
cashier started the day. Hiding a button in the browser is not security; this is.
"""
import logging
import threading
import time

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from pymongo.database import Database
from pymongo.errors import PyMongoError

from .. import config, live, staff as stf, whatsapp as wa
from ..dashboard import DashError
from ..dashboard.actions import ACTIONS
from ..dashboard.screens import Ctx, SCREENS, frame, starts_day_first
from ..db import get_db
from .auth import current_staff

log = logging.getLogger("api")
router = APIRouter(prefix="/dash", tags=["Staff dashboard"])
MEMORY_KEYS = ("orders", "bookings", "complaints", "tables")
_sweep = {"at": 0.0, "lock": threading.Lock()}


def _ctx(db, me: dict, branch_id: str, q: dict) -> Ctx:
    if not db["branches"].find_one({"_id": branch_id}, {"_id": 1}):
        raise HTTPException(404, "Unknown branch.")
    if not stf.can_use_branch(me, branch_id):
        raise HTTPException(403, "Your account is not set up for this branch.")
    return Ctx(db=db, me=me, branch_id=branch_id, q=q)


def _run(c: Ctx, name: str, table: dict, *, open_before_day: tuple = ()):
    if name not in table:
        raise HTTPException(404, f"Unknown: {name}")
    function, permissions = table[name]
    if name not in open_before_day and starts_day_first(c):
        raise HTTPException(409, "Start the day first.")
    if permissions and not c.may(*permissions):
        raise HTTPException(403, f"Your role ({c.me.get('role')}) cannot do this.")
    try:
        return function(c)
    except (HTTPException, PyMongoError):
        raise
    except (KeyError, TypeError, ValueError) as exc:
        if type(exc).__module__.startswith("app."):                 # ApprovalError, ReportError ...: written for people
            raise HTTPException(409, str(exc))
        log.exception("Dashboard %s: the form could not be read", name)
        raise HTTPException(422, "Something in the form is missing or not a number. Check it and try again.")
    except (DashError, Exception) as exc:
        if type(exc).__module__.startswith("app."):                 # OrderError, BillError ...
            raise HTTPException(getattr(exc, "status", None) or 409, str(exc))
        raise


@router.get("", summary="Who am I, my branches and permissions, and the choices for the forms")
def start(me: dict = Depends(current_staff), db: Database = Depends(get_db)):
    branches = [{"id": b["_id"], "name": b["branch_name"]} for b in db["branches"].find({}, {"branch_name": 1}).sort("_id")
                if stf.can_use_branch(me, b["_id"])]
    return {"user": {"username": me.get("username"), "name": me["name"], "role": me["role"],
                     "role_label": stf.ROLE_DEFAULTS.get(me["role"], (me["role"],))[0], "all_branches": not me.get("branch_ids")},
            "branches": branches, "permissions": sorted(stf.permissions(db, me)), "idle_minutes": config.STAFF_IDLE_MINUTES,
            "tablet_idle_minutes": config.STAFF_TABLET_IDLE_MINUTES, "tips": list(config.TIP_PRESETS),
            "sound": config.STAFF_ALERT_SOUND, "auto_accept": config.ORDER_AUTO_ACCEPT}


@router.get("/{branch_id}/screen/{name}", summary="What a screen shows")
def screen(branch_id: str, name: str, request: Request, me: dict = Depends(current_staff), db: Database = Depends(get_db)):
    return _run(_ctx(db, me, branch_id, dict(request.query_params)), name, SCREENS)


@router.post("/{branch_id}/do/{name}", summary="What a button does")
def do(branch_id: str, name: str, body: dict = Body(default_factory=dict), me: dict = Depends(current_staff),
       db: Database = Depends(get_db)):
    return _run(_ctx(db, me, branch_id, body), name, ACTIONS, open_before_day=("day.start", "attendance.in", "attendance.out"))


def _memory(sent, branch_id: str) -> dict:
    """What this browser has already announced. It only decides which alerts IT gets, but its shape is still checked."""
    m, sent = live.new_memory(branch_id), sent if isinstance(sent, dict) else {}
    if sent.get("branch") != branch_id:
        return m
    for key in MEMORY_KEYS:
        if isinstance(sent.get(key), list):
            m[key] = {str(x) for x in sent[key][:500]}
    if isinstance(sent.get("chats"), dict):
        m["chats"] = {str(k): int(v) for k, v in list(sent["chats"].items())[:200] if isinstance(v, int)}
    if isinstance(sent.get("since"), str) and len(sent["since"]) < 40:
        m["since"] = sent["since"]
    if isinstance(sent.get("last_ring"), (int, float)):
        m["last_ring"] = float(sent["last_ring"])
    return m


def _whatsapp_sweep(db) -> None:
    """WhatsApp chats nobody answered: tell the customer. At most every 10 seconds, however many screens are open."""
    if not wa.enabled() or not _sweep["lock"].acquire(blocking=False):
        return
    try:
        if time.monotonic() - _sweep["at"] >= 10:
            _sweep["at"] = time.monotonic()
            wa.sweep(db)
    except Exception as exc:
        log.warning("WhatsApp chats could not be checked: %s", exc)
    finally:
        _sweep["lock"].release()


@router.post("/{branch_id}/pulse", summary="Top bar, small numbers in the menu, and new things to ring for")
def pulse(branch_id: str, body: dict = Body(default_factory=dict), me: dict = Depends(current_staff),
          db: Database = Depends(get_db)):
    c = _ctx(db, me, branch_id, {})
    shown = frame(c)
    if shown["start_day_first"]:
        return {**shown, "events": [], "memory": None}
    accept, cook = c.may("orders.accept"), c.may("kitchen.update")
    watch = ("kitchen" if accept or cook else "") if config.ORDER_AUTO_ACCEPT else "accept" if accept else "kitchen" if cook else ""
    chats = c.may("chats.reply") and config.LIVE_CHAT_ENABLED
    if chats:
        _whatsapp_sweep(db)
    memory = _memory(body.get("memory"), branch_id)
    events = live.check(db, memory, watch=watch, bookings=c.may("reservations.manage", "floor.manage"), chats=chats,
                        complaints=c.may("complaints.manage"), tables=c.may("floor.manage"))
    for key in MEMORY_KEYS:
        memory[key] = sorted(memory[key]) if memory[key] is not None else None
    return {**shown, "events": events, "memory": memory}
