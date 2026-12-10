"""
Who is calling the staff API, and what may they do? Plus /auth, /staff and /activity. The rules live in app/staff.py.

    POST /auth/login            {"username", "pin"}  -> {"token", "expires", "user", "permissions"}
    POST /auth/logout           (with the token)     -> the token stops working
    GET  /auth/me               who am I, what may I do
    POST /auth/pin              {"old_pin", "new_pin"}  change your own PIN

    GET  /staff/users                          GET  /staff/roles               GET /staff/permissions
    POST /staff/users                          PUT  /staff/roles/{role}        {"permissions": [...]}
    PATCH /staff/users/{username}              {"name", "role", "branch_ids", "active"}
    POST /staff/users/{username}/pin           {"pin"}   (admin reset)
    GET  /activity?branch_id=&action=&by=&ref=&date_from=&date_to=&limit=

How a request is let in (current_staff):
    1. header  X-Staff-Key: <STAFF_API_KEY>       -> the back office "system" user, may do everything
    2. header  Authorization: Bearer <token>      -> that person, with their role's permissions and branches
    3. no staff account exists yet                -> open, exactly as in Phases 1-3 (only if STAFF_API_KEY is not set)
    anything else                                 -> 401
"""
import hmac

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from pymongo.database import Database

from .. import activity
from .. import config
from .. import staff as staff_svc
from ..db import get_db
from ..money import ApprovalError


# ---------------------------------------------------------------- dependencies used by every staff router
def current_staff(authorization: str | None = Header(None, description="Bearer <token> from POST /auth/login"),
                  x_staff_key: str | None = Header(None, description="Back-office key (STAFF_API_KEY)"),
                  db: Database = Depends(get_db)) -> dict:
    key = config.STAFF_API_KEY
    if key and x_staff_key and hmac.compare_digest(x_staff_key.encode(), key.encode()):
        return staff_svc.SYSTEM
    if authorization:
        scheme, _, token = authorization.partition(" ")
        user = staff_svc.user_for_token(db, token.strip()) if scheme.lower() == "bearer" and token.strip() else None
        if user is None:
            raise HTTPException(401, "Your login has expired or is not valid. Log in again: POST /auth/login",
                                headers={"WWW-Authenticate": "Bearer"})
        return user
    if not staff_svc.logins_on(db):
        if key:
            raise HTTPException(401, "Missing or wrong X-Staff-Key header")
        return staff_svc.OPEN
    raise HTTPException(401, "Log in first: POST /auth/login, then send  Authorization: Bearer <token>",
                        headers={"WWW-Authenticate": "Bearer"})


# Kept so older imports keep working: a router that only needs "someone allowed in".
require_staff_key = current_staff


def need(permission: str):
    """Dependency: the caller must have this permission. Returns the user."""
    def check(user: dict = Depends(current_staff), db: Database = Depends(get_db)) -> dict:
        if not staff_svc.can(db, user, permission):
            raise HTTPException(403, f"Your role ({user['role']}) cannot do this: {staff_svc.PERMISSIONS[permission].lower()}.")
        return user
    return check


def need_any(*permission_list: str):
    def check(user: dict = Depends(current_staff), db: Database = Depends(get_db)) -> dict:
        if not any(staff_svc.can(db, user, p) for p in permission_list):
            raise HTTPException(403, f"Your role ({user['role']}) cannot see this.")
        return user
    return check


def check_permission(db, user: dict, permission: str, branch_id: str | None = None) -> None:
    try:
        staff_svc.require(db, user, permission, branch_id)
    except staff_svc.StaffError as exc:
        raise HTTPException(exc.status, str(exc))


def check_branch(user: dict, branch_id: str | None) -> None:
    if branch_id and not staff_svc.can_use_branch(user, branch_id):
        raise HTTPException(403, "Your account is not set up for this branch.")


def branch_filter(user: dict, branch_id: str | None) -> str | None:
    """For list endpoints: people limited to some branches only see those."""
    check_branch(user, branch_id)
    if branch_id or not user.get("branch_ids"):
        return branch_id
    if len(user["branch_ids"]) == 1:
        return user["branch_ids"][0]
    raise HTTPException(422, "Choose a branch: add ?branch_id=")


def branch_id_of(db, text) -> str | None:
    """'PECHS' or 'UTG-KHI-001' -> the branch id (None if unknown: the service gives the proper error)."""
    wanted = " ".join(str(text or "").split()).lower()
    for b in db["branches"].find({}, {"branch_name": 1}):
        if wanted in (b["_id"].lower(), b["branch_name"].lower()):
            return b["_id"]
    return None


def actor(user: dict, typed: str | None = None) -> str:
    """The name written into histories: the logged-in person. Only the open / system modes use the typed name."""
    if user.get("username"):
        return user["name"]
    return typed or user["name"]


def approval(db, permission: str, user: dict, *, approver_username=None, approver_pin=None, approved_by=None):
    try:
        return staff_svc.approve(db, permission, user=user, username=approver_username, pin=approver_pin,
                                 approved_by=approved_by)
    except ApprovalError as exc:
        raise HTTPException(403, str(exc))


# ---------------------------------------------------------------- /auth
auth_router = APIRouter(prefix="/auth", tags=["Staff login"])
staff_router = APIRouter(prefix="/staff", tags=["Staff accounts"])
activity_router = APIRouter(prefix="/activity", tags=["Activity log"])


def _fail(exc: staff_svc.StaffError):
    raise HTTPException(exc.status, str(exc))


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(..., max_length=30)
    pin: str = Field(..., max_length=64)


class OwnPinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    old_pin: str = Field(..., max_length=64)
    new_pin: str = Field(..., max_length=64)


class UserIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(..., max_length=30)
    name: str = Field(..., max_length=40)
    role: str
    pin: str = Field(..., max_length=64)
    branch_ids: list[str] = Field(default_factory=list, description="Empty = every branch")


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(None, max_length=40)
    role: str | None = None
    branch_ids: list[str] | None = None
    active: bool | None = None


class PinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pin: str = Field(..., max_length=64)


class RoleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    permissions: list[str]


def _me(db, user: dict) -> dict:
    return {"user": user, "permissions": sorted(staff_svc.permissions(db, user)), "logins_on": staff_svc.logins_on(db)}


@auth_router.post("/login", summary="Log in with username + PIN; send the token as  Authorization: Bearer <token>")
def login(body: LoginIn, db: Database = Depends(get_db)):
    try:
        user = staff_svc.login(db, body.username, body.pin)
    except staff_svc.StaffError as exc:
        _fail(exc)
    return {**staff_svc.issue_token(db, user), **_me(db, user)}


@auth_router.post("/logout", summary="End this login (the token stops working)")
def logout(authorization: str | None = Header(None), user: dict = Depends(current_staff), db: Database = Depends(get_db)):
    if user.get("username") and authorization:
        staff_svc.logout(db, user, token=authorization.partition(" ")[2].strip())
    return {"ok": True}


@auth_router.get("/me", summary="Who am I and what may I do")
def me(user: dict = Depends(current_staff), db: Database = Depends(get_db)):
    return _me(db, user)


@auth_router.post("/pin", summary="Change your own PIN (you are logged out everywhere afterwards)")
def change_own_pin(body: OwnPinIn, user: dict = Depends(current_staff), db: Database = Depends(get_db)):
    if not user.get("username"):
        raise HTTPException(409, "Log in as a person to change a PIN.")
    try:
        staff_svc.set_pin(db, user["username"], body.new_pin, old_pin=body.old_pin, by=user["name"])
    except staff_svc.StaffError as exc:
        _fail(exc)
    return {"ok": True}


# ---------------------------------------------------------------- /staff
@staff_router.get("/permissions", summary="Every permission and what it allows")
def permission_list(_: dict = Depends(current_staff)):
    return staff_svc.PERMISSIONS


@staff_router.get("/roles", summary="Roles and their permissions")
def roles(_: dict = Depends(need("staff.manage")), db: Database = Depends(get_db)):
    return staff_svc.list_roles(db)


@staff_router.put("/roles/{role}", summary="Change what a role may do (admin always keeps everything)")
def set_role(role: str, body: RoleIn, user: dict = Depends(need("staff.manage")), db: Database = Depends(get_db)):
    try:
        return staff_svc.set_role_permissions(db, role, body.permissions, by=actor(user))
    except staff_svc.StaffError as exc:
        _fail(exc)


@staff_router.get("/users", summary="Staff accounts")
def users(_: dict = Depends(need("staff.manage")), db: Database = Depends(get_db)):
    return staff_svc.list_users(db)


@staff_router.post("/users", status_code=201, summary="Add a staff account")
def add_user(body: UserIn, user: dict = Depends(need("staff.manage")), db: Database = Depends(get_db)):
    try:
        return staff_svc.create_user(db, **body.model_dump(), by=actor(user))
    except staff_svc.StaffError as exc:
        _fail(exc)


@staff_router.patch("/users/{username}", summary="Change name, role, branches; active=false blocks the account")
def change_user(username: str, body: UserUpdate, user: dict = Depends(need("staff.manage")), db: Database = Depends(get_db)):
    try:
        return staff_svc.update_user(db, username, **body.model_dump(), by=actor(user))
    except staff_svc.StaffError as exc:
        _fail(exc)


@staff_router.post("/users/{username}/pin", summary="Set a new PIN for someone (also unlocks the account)")
def reset_pin(username: str, body: PinIn, user: dict = Depends(need("staff.manage")), db: Database = Depends(get_db)):
    try:
        staff_svc.set_pin(db, username, body.pin, by=actor(user))
    except staff_svc.StaffError as exc:
        _fail(exc)
    return {"ok": True}


# ---------------------------------------------------------------- /activity
@activity_router.get("", summary="Who did what, newest first")
def activity_list(branch_id: str | None = None, action: str | None = Query(None, description="e.g. bill. or bill.void"),
                  by: str | None = None, ref: str | None = Query(None, description="an order, booking, bill or day number"),
                  date_from: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                  date_to: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
                  limit: int = Query(200, ge=1, le=2000),
                  user: dict = Depends(need("activity.view")), db: Database = Depends(get_db)):
    check_branch(user, branch_id)
    rows = activity.search(db, branch_id=branch_id, action=action, by=by, ref=ref, date_from=date_from, date_to=date_to,
                           limit=limit)
    if user.get("branch_ids"):
        rows = [r for r in rows if not r.get("branch_id") or r["branch_id"] in user["branch_ids"]]
    return rows
