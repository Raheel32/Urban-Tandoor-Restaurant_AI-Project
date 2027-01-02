"""
STAFF ACCOUNTS - who is using the staff app / API, what their role allows, and manager approvals. ONE place for the rules.

    staff_users     one document per person: username, name, role, branches, PIN hash, failed tries, lock
    staff_roles     admin / manager / cashier / care / host / waiter / kitchen with their permission lists (admins can edit them)
    staff_sessions  API login tokens (only a SHA-256 hash of the token is stored); they expire on their own

How a PIN is kept: never as text. We store PBKDF2-HMAC-SHA256(PIN, random salt, many rounds). To check a PIN we run the same
function again and compare the results with hmac.compare_digest (constant time). Even someone who reads the database cannot
turn the hash back into the PIN, and two people with the same PIN get different hashes because their salts differ.

Lockout: STAFF_MAX_FAILED_LOGINS wrong PINs in a row lock the account for STAFF_LOCK_MINUTES (a 4-digit PIN has only 10,000
possibilities, so guessing has to be slowed down). A correct PIN resets the counter.

"Logins on" = at least one staff account exists. Until then the API stays open exactly as in Phases 1-3 (handy on your own
PC and for the tests); the staff app asks you to create the first admin.

Approvals (discounts, voids, cash taken out): the person doing it either HAS the permission (a manager) or a manager types
their username + PIN on the same screen. Both paths give an `Approval`; the bill and day services only accept that once
logins are on, so an approval can never be faked by typing a name.
"""
import hashlib
import hmac
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from chatbot.clock import now_pkt
from . import activity
from . import config
from .common import clean, iso
from .money import ApprovalError, check_approval

log = logging.getLogger(__name__)

USERS, ROLES, SESSIONS = "staff_users", "staff_roles", "staff_sessions"

# ---------------------------------------------------------------- permissions and roles
PERMISSIONS = {
    "orders.view": "See today's orders (Today screen)",
    "orders.accept": "Accept or reject new orders",
    "kitchen.update": "Mark orders ready (Kitchen screen)",
    "orders.handover": "Hand over pickup / dine-in orders, send out and complete deliveries",
    "orders.cancel": "Cancel an accepted order",
    "floor.manage": "Seat guests and walk-ins, clear tables (Floor screen)",
    "reservations.manage": "Take, cancel and mark no-show bookings",
    "tables.edit": "Change a table's seats, name or take it out of use",
    "bills.manage": "Make and print bills (taking the money needs payments.take)",
    "discounts.approve": "Approve discounts",
    "voids.approve": "Approve voiding a bill (and its refunds)",
    "day.manage": "Day Close: totals, cash in, count the drawer and Close Day (can also start the day)",
    "cash_out.approve": "Approve taking cash out of the drawer",
    "reports.view": "See reports",
    "activity.view": "See the activity log",
    "staff.manage": "Add staff, reset PINs, change roles and permissions",
    "branches.manage": "Branches: change a branch's address, add tables",
    # Phase 5: inventory and purchasing (docs/INVENTORY.md)
    "inventory.view": "See stock levels, deliveries and purchase orders",
    "inventory.receive": "Receive supplier deliveries into stock",
    "inventory.waste": "Record wastage and stock corrections",
    "inventory.count": "Count stock (stock-take)",
    "inventory.approve": "Approve big wastage/corrections and stock-count results",
    "purchasing.manage": "Make, send, close and cancel purchase orders",
    "purchasing.approve": "Approve purchase orders",
    "catalog.edit": "Change menu, deals, ingredients, suppliers and branches through the data API",
    # Phase 6: the AI manager assistant (docs/ASSISTANT.md). It only sees what the person's other permissions allow.
    "assistant.use": "Ask the AI manager assistant (it can only read, and prepare draft purchase orders)",
    # Customer app accounts (docs/APP_API.md)
    "customers.manage": "See customer app accounts, reset a customer's PIN, delete an account",
    # Delivery areas, opening hours and deals (docs/DELIVERY.md)
    "store.manage": "Change delivery areas and fees, opening hours, close a branch for now, deals, and the menu "
                    "(prices, switch dishes on or off, coming-soon dishes)",
    # Talk to staff in the chat (docs/LIVE_CHAT.md)
    "chats.reply": "Answer customers who asked to talk to staff (Live chats)",
    "chats.view": "Read past customer chats (Chat history)",
    # Complaints (docs/COMPLAINTS.md). A credit on the next order also needs discounts.approve.
    "complaints.manage": "See customer complaints, add notes and resolve them",
    "printing.manage": "Change the printer settings: paper, copies, auto-print, bill text and logo, kitchen stations",
    "day.start": "Start Day: count the opening cash (without day.manage: the other screens open after that)",
    "riders.manage": "Add riders, change their PIN and branches, switch them off",      # docs/RIDERS.md
    "loyalty.view": "See loyalty points: totals, members and their history (Loyalty screen)",   # docs/LOYALTY.md
    "ratings.view": "See customers' ratings and comments (Ratings screen)",          # docs/RATINGS.md
    # Marketing consent (docs/MARKETING.md)
    "leads.view": "See which customers agreed to receive offers (Leads; numbers are masked)",
    "leads.export": "Download the offers list with full phone numbers (CSV; every download is logged)",
    "orders.create": "Make orders for guests: takeaway, phone orders, tables (New order screen)",        # docs/STAFF_ORDERS.md
    "raast.manage": "Change the bank account of the payment QR code (Raast)",                            # docs/RAAST.md
    "charges.manage": "Change the list of extra charges for bills (Birthday set-up, Packing ...)",       # docs/BILLING.md
    "attendance.manage": "See and correct everybody's attendance (Attendance screen)",                  # docs/ATTENDANCE.md
    "expenses.manage": "Write down expenses: rent, electricity, repairs (Expenses screen)",              # docs/EXPENSES.md
    "payroll.manage": "See and pay salaries and advances (Salaries screen; private numbers)",           # docs/SALARIES.md
    "profit.view": "See the profit of a month (Profit screen; includes all salaries together)",        # docs/PROFIT.md
    "tax.manage": "Try out tax invoices (Tax invoices screen; nothing is live)",                        # docs/TAX_INVOICES.md
    "suppliers.pay": "Supplier payments: see what is owed, write down payments, days to pay",           # docs/SUPPLIERS.md
    "schedule.manage": "Change the weekly staff schedule (people with attendance.manage can look)",     # docs/SCHEDULE.md
    "owner.report": "See the monthly report for the owner (includes profit and all salaries together)",  # docs/MONTHLY_REPORT.md
    "giftcards.sell": "Sell gift cards (a new code or a cancelled card needs a manager)",                # docs/GIFT_CARDS.md
    # Roles, second version (docs/ROLES.md)
    "payments.take": "Take money: bill payments, riders' cash, and checking that an online transfer arrived",
    "customers.delete": "Delete a customer's app account",
}
ALL = tuple(PERMISSIONS)
# Permissions that existed before a role document recorded which ones it already knows about (Phase 4). A permission added
# later is given to a role ONCE, by its default, the first time the app starts after the upgrade; after that an admin's
# choice is never overwritten.
PHASE4_PERMISSIONS = tuple(ALL[:ALL.index("staff.manage") + 1])
ROLE_DEFAULTS = {
    "admin": ("Admin", ALL),                                          # always everything; cannot be reduced
    "manager": ("Manager", tuple(p for p in ALL if p not in ("staff.manage", "branches.manage", "raast.manage", "payroll.manage", "profit.view",
                                                         "tax.manage", "schedule.manage", "owner.report"))),
    "cashier": ("Cashier", ("orders.view", "orders.create", "orders.accept", "orders.handover", "bills.manage", "payments.take",
                            "day.start", "giftcards.sell")),
    "care": ("Customer Care", ("orders.view", "orders.create", "orders.accept", "orders.cancel", "reservations.manage",
                               "customers.manage", "chats.reply", "chats.view", "complaints.manage", "loyalty.view",
                               "ratings.view")),
    "host": ("Host", ("orders.view", "floor.manage", "reservations.manage")),
    "waiter": ("Waiter", ("orders.view", "orders.create", "orders.handover", "floor.manage", "bills.manage")),
    "kitchen": ("Kitchen", ("orders.view", "kitchen.update", "inventory.view", "inventory.receive", "inventory.waste",
                            "inventory.count")),
}
# The roles were divided again when Customer Care came (docs/ROLES.md). A role saved before that is changed ONCE, and only in
# these points: everything else an admin chose stays, and an admin can give any of it back afterwards.
ROLE_LAYOUT = 2
LAYOUT_2 = {"cashier": (("orders.accept",), ("chats.reply", "complaints.manage")), "waiter": ((), ("orders.accept",)),
            "kitchen": ((), ("orders.cancel",))}                       # role: (gets, gives up)
USERNAME_RE = re.compile(r"^[a-z][a-z0-9._-]{2,29}$")


class StaffError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Approval:
    """Proof that a manager approved something. Only this module creates them (after checking a login or a PIN)."""
    name: str
    username: str | None
    permission: str


# ---------------------------------------------------------------- PIN hashing
def hash_pin(pin: str, salt: bytes | None = None, rounds: int | None = None) -> dict:
    salt = salt or secrets.token_bytes(16)
    rounds = rounds or config.STAFF_PIN_ROUNDS
    digest = hashlib.pbkdf2_hmac("sha256", str(pin).encode(), salt, rounds)
    return {"pin_hash": digest.hex(), "pin_salt": salt.hex(), "pin_rounds": rounds}


def _pin_matches(user: dict, pin) -> bool:
    if not user.get("pin_hash") or pin in (None, ""):
        return False
    again = hash_pin(str(pin), bytes.fromhex(user["pin_salt"]), int(user["pin_rounds"]))["pin_hash"]
    return hmac.compare_digest(again, user["pin_hash"])


def check_new_pin(pin, username: str = "") -> str:
    pin = str(pin or "")
    if len(pin) < config.STAFF_MIN_PIN_LENGTH:
        raise StaffError(f"The PIN must have at least {config.STAFF_MIN_PIN_LENGTH} characters.")
    if len(pin) > 64:
        raise StaffError("The PIN is too long (64 characters at most).")
    if len(set(pin)) == 1 or pin in ("1234", "12345", "123456", "1234567", "12345678", "0123", "4321"):
        raise StaffError("That PIN is too easy to guess. Choose another one.")
    if username and pin.lower() == username.lower():
        raise StaffError("The PIN cannot be the same as the username.")
    return pin


# ---------------------------------------------------------------- roles
def ensure_roles(db) -> None:
    """Create the built-in roles if they are missing, and hand out NEW permissions (added by a later phase) by their
    defaults. Never takes away or re-adds anything an admin has changed: each role remembers which permissions it knows."""
    for role, (label, perms) in ROLE_DEFAULTS.items():
        db[ROLES].update_one({"_id": role}, {"$setOnInsert": {"label": label, "permissions": list(perms), "builtin": True,
                                                              "known": list(ALL), "layout": ROLE_LAYOUT}}, upsert=True)
        doc = db[ROLES].find_one({"_id": role})
        known = set(doc.get("known") or PHASE4_PERMISSIONS)
        new = [p for p in ALL if p not in known]
        if new:
            given = [p for p in new if p in perms]
            db[ROLES].update_one({"_id": role}, {"$addToSet": {"permissions": {"$each": given}, "known": {"$each": new}}})
            if role == "cashier" and "day.start" in new:      # once, at this upgrade: Day Close is for managers now
                db[ROLES].update_one({"_id": role}, {"$pull": {"permissions": "day.manage"}})
        if role != "admin" and doc.get("layout", 1) < ROLE_LAYOUT:
            gets, loses = LAYOUT_2.get(role, ((), ()))
            if role != "waiter" and "bills.manage" in doc.get("permissions", ()):      # could take payments before: still can
                gets = (*gets, "payments.take")
            if db[ROLES].update_one({"_id": role, "layout": doc.get("layout")}, {"$set": {"layout": ROLE_LAYOUT}}).modified_count:
                db[ROLES].update_one({"_id": role}, {"$addToSet": {"permissions": {"$each": list(gets)}}})
                db[ROLES].update_one({"_id": role}, {"$pullAll": {"permissions": list(loses)}})


def list_roles(db) -> list:
    ensure_roles(db)
    found = {r["_id"]: r for r in db[ROLES].find()}
    return [{"role": role, "label": found[role]["label"], "permissions": role_permissions(db, role)} for role in ROLE_DEFAULTS]


def role_permissions(db, role: str) -> list:
    if role == "admin":
        return list(ALL)
    doc = db[ROLES].find_one({"_id": role})
    perms = doc["permissions"] if doc else list(ROLE_DEFAULTS.get(role, ("", ()))[1])
    return [p for p in ALL if p in perms]


def set_role_permissions(db, role: str, permissions, *, by: str = "admin", now_fn=now_pkt) -> dict:
    if role not in ROLE_DEFAULTS:
        raise StaffError(f"Unknown role '{role}'. Roles: {', '.join(ROLE_DEFAULTS)}.", 404)
    if role == "admin":
        raise StaffError("The admin role always has every permission, so nobody can lock themselves out.", 409)
    unknown = [p for p in permissions if p not in PERMISSIONS]
    if unknown:
        raise StaffError(f"Unknown permission(s): {', '.join(unknown)}.")
    ensure_roles(db)
    before = role_permissions(db, role)
    perms = [p for p in ALL if p in permissions]
    db[ROLES].update_one({"_id": role}, {"$set": {"permissions": perms, "known": list(ALL), "updated_at": iso(now_fn())}})
    added, removed = sorted(set(perms) - set(before)), sorted(set(before) - set(perms))
    activity.log(db, "staff.role_changed", by=by, ref=role,
                 detail=", ".join([*(f"+{p}" for p in added), *(f"-{p}" for p in removed)]) or "no change", now=now_fn())
    return {"role": role, "label": ROLE_DEFAULTS[role][0], "permissions": perms}


# ---------------------------------------------------------------- users
def logins_on(db) -> bool:
    return db[USERS].find_one({}, {"_id": 1}) is not None


def public(user: dict | None) -> dict | None:
    if user is None:
        return None
    keep = ("name", "role", "branch_ids", "active", "created_at", "created_by", "last_login_at", "locked_until", "updated_at")
    return {"username": user["_id"], **{k: user.get(k) for k in keep}}


def get_user(db, username: str) -> dict | None:
    return public(db[USERS].find_one({"_id": str(username or "").strip().lower()}))


def list_users(db, include_inactive: bool = True) -> list:
    query = {} if include_inactive else {"active": True}
    return [public(u) for u in db[USERS].find(query).sort("_id", 1)]


def _check_branches(db, branch_ids) -> list:
    wanted = [str(b).strip() for b in (branch_ids or []) if str(b).strip()]
    known = {b["_id"] for b in db["branches"].find({}, {"_id": 1})}
    unknown = [b for b in wanted if b not in known]
    if unknown:
        raise StaffError(f"Unknown branch id(s): {', '.join(unknown)}.")
    return sorted(set(wanted))


def _check_name(db, name: str, username: str | None = None) -> str:
    tidy = clean(name, 40)
    if len(tidy) < 2:
        raise StaffError("Enter the person's name (at least 2 letters).")
    other = db[USERS].find_one({"name_key": tidy.lower(), "active": True, **({"_id": {"$ne": username}} if username else {})})
    if other:
        raise StaffError(f"Another active account is already called '{tidy}'. Add a surname or initial so the history "
                         "shows who did what.", 409)
    return tidy


def create_user(db, *, username, name, role, pin, branch_ids=None, by: str = "admin", now_fn=now_pkt) -> dict:
    username = str(username or "").strip().lower()
    if not USERNAME_RE.match(username):
        raise StaffError("Username: 3-30 characters, starting with a letter; letters, digits, . _ - only (e.g. sana.k).")
    if role not in ROLE_DEFAULTS:
        raise StaffError(f"Unknown role '{role}'. Roles: {', '.join(ROLE_DEFAULTS)}.")
    clean_name = _check_name(db, name)
    now = now_fn()
    doc = {"_id": username, "name": clean_name, "name_key": clean_name.lower(), "role": role,
           "branch_ids": _check_branches(db, branch_ids), "active": True, "failed": 0, "locked_until": None,
           **hash_pin(check_new_pin(pin, username)), "created_at": iso(now), "created_by": clean(by) or "admin",
           "updated_at": iso(now), "last_login_at": None}
    ensure_roles(db)
    try:
        db[USERS].insert_one(doc)
    except Exception as exc:                               # DuplicateKeyError
        if db[USERS].find_one({"_id": username}):
            raise StaffError(f"The username '{username}' is taken.", 409) from exc
        raise
    activity.log(db, "staff.user_created", by=by, ref=username, detail=f"{clean_name} as {role}", now=now)
    return public(doc)


def create_first_admin(db, *, username, name, pin, now_fn=now_pkt) -> dict:
    """Only while NO account exists. Afterwards admins add people from the Staff screen."""
    if logins_on(db):
        raise StaffError("Staff accounts already exist. Ask an admin to add you.", 409)
    return create_user(db, username=username, name=name, role="admin", pin=pin, by="first-run setup", now_fn=now_fn)


def _active_admins(db, except_username: str | None = None) -> int:
    query = {"role": "admin", "active": True}
    if except_username:
        query["_id"] = {"$ne": except_username}
    return db[USERS].count_documents(query)


def update_user(db, username: str, *, name=None, role=None, branch_ids=None, active=None, by: str = "admin",
                now_fn=now_pkt) -> dict:
    user = db[USERS].find_one({"_id": str(username or "").strip().lower()})
    if user is None:
        raise StaffError(f"No staff account '{username}'.", 404)
    changes: dict = {}
    if name is not None and clean(name, 40) != user["name"]:
        changes["name"] = _check_name(db, name, user["_id"])
        changes["name_key"] = changes["name"].lower()
    if role is not None and role != user["role"]:
        if role not in ROLE_DEFAULTS:
            raise StaffError(f"Unknown role '{role}'.")
        changes["role"] = role
    if branch_ids is not None:
        changes["branch_ids"] = _check_branches(db, branch_ids)
    if active is not None and bool(active) != user["active"]:
        changes["active"] = bool(active)
        if active:
            changes.update(failed=0, locked_until=None)
    losing_admin = user["role"] == "admin" and user["active"] and (changes.get("role", "admin") != "admin"
                                                                    or changes.get("active") is False)
    if losing_admin and _active_admins(db, except_username=user["_id"]) == 0:
        raise StaffError("This is the last active admin. Make someone else admin first.", 409)
    if not changes:
        return public(user)
    now = now_fn()
    changes["updated_at"] = iso(now)
    db[USERS].update_one({"_id": user["_id"]}, {"$set": changes})
    if changes.get("active") is False or "role" in changes:
        db[SESSIONS].delete_many({"username": user["_id"]})     # signed out everywhere: the new rights apply at once
    shown = {k: v for k, v in changes.items() if k not in ("updated_at", "name_key", "failed", "locked_until")}
    activity.log(db, "staff.user_changed", by=by, ref=user["_id"], detail=", ".join(f"{k}={v}" for k, v in shown.items()), now=now)
    return get_user(db, user["_id"])


def set_pin(db, username: str, new_pin, *, by: str = "admin", old_pin=None, now_fn=now_pkt) -> None:
    """Admins reset anyone's PIN (old_pin=None). People change their own PIN by giving the old one."""
    user = db[USERS].find_one({"_id": str(username or "").strip().lower()})
    if user is None:
        raise StaffError(f"No staff account '{username}'.", 404)
    if old_pin is not None and not _pin_matches(user, old_pin):
        raise StaffError("Your current PIN is not right.", 403)
    now = now_fn()
    db[USERS].update_one({"_id": user["_id"]}, {"$set": {**hash_pin(check_new_pin(new_pin, user["_id"])), "failed": 0,
                                                         "locked_until": None, "updated_at": iso(now)}})
    db[SESSIONS].delete_many({"username": user["_id"]})
    activity.log(db, "staff.pin_changed" if old_pin is not None else "staff.pin_reset", by=by, ref=user["_id"], now=now)


# ---------------------------------------------------------------- checking a PIN (login and approvals)
def verify(db, username, pin, *, purpose: str = "login", now_fn=now_pkt) -> dict:
    """Username + PIN -> the user (public form) or StaffError. Counts wrong tries and locks the account."""
    now = now_fn()
    username = str(username or "").strip().lower()
    user = db[USERS].find_one({"_id": username})
    if user is None or not user.get("active"):
        _pin_matches({"pin_hash": "00", "pin_salt": "00", "pin_rounds": config.STAFF_PIN_ROUNDS}, pin or "x")  # same time
        activity.log(db, f"staff.{purpose}_failed", by=username or "?", ref=username or None, detail="unknown or inactive", now=now)
        raise StaffError("Wrong username or PIN.", 401)
    if user.get("locked_until") and user["locked_until"] > iso(now):
        raise StaffError(f"Too many wrong PINs. {user['name']}'s account is locked until "
                         f"{datetime.fromisoformat(user['locked_until']):%H:%M}.", 423)
    if not _pin_matches(user, pin):
        failed = int(user.get("failed") or 0) + 1
        update: dict = {"failed": failed}
        locked = failed >= config.STAFF_MAX_FAILED_LOGINS
        if locked:
            update.update(failed=0, locked_until=iso(now + timedelta(minutes=config.STAFF_LOCK_MINUTES)))
        db[USERS].update_one({"_id": username}, {"$set": update})
        activity.log(db, f"staff.{purpose}_failed", by=username, ref=username,
                     detail="account locked" if locked else f"wrong PIN ({failed})", now=now)
        if locked:
            raise StaffError(f"Too many wrong PINs. The account is locked for {config.STAFF_LOCK_MINUTES} minutes.", 423)
        raise StaffError("Wrong username or PIN.", 401)
    update = {"failed": 0, "locked_until": None}
    if purpose == "login":
        update["last_login_at"] = iso(now)
    db[USERS].update_one({"_id": username}, {"$set": update})
    return public({**user, **update})


def login(db, username, pin, *, now_fn=now_pkt) -> dict:
    user = verify(db, username, pin, purpose="login", now_fn=now_fn)
    activity.log(db, "staff.login", by=user["name"], ref=user["username"], now=now_fn())
    return user


def logout(db, user: dict, *, token: str | None = None, now_fn=now_pkt) -> None:
    if token:
        db[SESSIONS].delete_one({"_id": _token_id(token)})
    activity.log(db, "staff.logout", by=user["name"], ref=user["username"], now=now_fn())


# ---------------------------------------------------------------- API tokens
def _token_id(token: str) -> str:
    return hashlib.sha256(str(token).encode()).hexdigest()


def issue_token(db, user: dict, *, now_fn=now_pkt) -> dict:
    token = secrets.token_urlsafe(32)
    now = now_fn()
    expires = now + timedelta(hours=config.STAFF_TOKEN_HOURS)
    db[SESSIONS].insert_one({"_id": _token_id(token), "username": user["username"], "created_at": iso(now),
                             "expires": iso(expires), "expires_at": expires.replace(tzinfo=None) - expires.utcoffset()})
    return {"token": token, "token_type": "bearer", "expires": iso(expires)}


def user_for_token(db, token: str, *, now_fn=now_pkt) -> dict | None:
    session = db[SESSIONS].find_one({"_id": _token_id(token)})
    if session is None or session["expires"] <= iso(now_fn()):
        return None
    user = get_user(db, session["username"])
    return user if user and user["active"] else None


# ---------------------------------------------------------------- what may this person do?
SYSTEM = {"username": None, "name": "system", "role": "system", "branch_ids": [], "active": True}   # X-Staff-Key
OPEN = {"username": None, "name": "staff", "role": "open", "branch_ids": [], "active": True}       # logins not set up yet


def permissions(db, user: dict | None) -> set:
    if not user:
        return set()
    if user["role"] in ("system", "open", "admin"):
        return set(ALL)
    return set(role_permissions(db, user["role"]))


def can(db, user: dict | None, permission: str, branch_id: str | None = None) -> bool:
    if permission not in PERMISSIONS:
        raise ValueError(f"Unknown permission {permission}")
    return permission in permissions(db, user) and can_use_branch(user, branch_id)


def can_use_branch(user: dict | None, branch_id: str | None) -> bool:
    return bool(user) and (not branch_id or not user.get("branch_ids") or branch_id in user["branch_ids"])


def require(db, user: dict | None, permission: str, branch_id: str | None = None) -> None:
    if not can(db, user, permission, branch_id):
        if user and permission in permissions(db, user):
            raise StaffError("Your account is not set up for this branch.", 403)
        raise StaffError(f"Your role cannot do this ({PERMISSIONS[permission].lower()}).", 403)


ORDER_STATUS_PERMISSION = {"CONFIRMED": "orders.accept", "REJECTED": "orders.accept", "READY": "kitchen.update",
                           "OUT_FOR_DELIVERY": "orders.handover", "COMPLETED": "orders.handover",
                           "CANCELLED": "orders.cancel"}
RESERVATION_STATUS_PERMISSION = {"SEATED": "floor.manage", "COMPLETED": "floor.manage", "NO_SHOW": "reservations.manage",
                                 "CANCELLED": "reservations.manage"}


def order_status_permission(current: str, new: str) -> str:
    """READY -> CONFIRMED is the kitchen's 'Undo', so it is a kitchen permission, not 'accept'."""
    if current == "READY" and new == "CONFIRMED":
        return "kitchen.update"
    return ORDER_STATUS_PERMISSION.get(new, "orders.accept")


# ---------------------------------------------------------------- approvals
def approve(db, permission: str, *, user: dict | None = None, username=None, pin=None, approved_by=None,
            now_fn=now_pkt):
    """Who approves this? Returns an Approval, or (only while logins are off) the typed approver name for the old check.

    1. the person logged in has the permission  -> approved by them
    2. else a manager's username + PIN is given -> checked (wrong PINs count towards the lockout)
    3. logins not set up yet                    -> the Phase 3 rule: a typed name (and MANAGER_CODE when set)
    """
    if not logins_on(db):
        return approved_by
    if user and user.get("role") == "system":                         # the X-Staff-Key back office
        return Approval(name=clean(approved_by) or "system", username=None, permission=permission)
    if user and user.get("username") and can(db, user, permission):
        return Approval(name=user["name"], username=user["username"], permission=permission)
    if not username or not pin:
        raise ApprovalError(f"This needs approval from someone allowed to {PERMISSIONS[permission].lower()}: "
                            "ask them to enter their username and PIN.")
    try:
        manager = verify(db, username, pin, purpose="approval", now_fn=now_fn)
    except StaffError as exc:
        raise ApprovalError(str(exc)) from exc
    if not can(db, manager, permission):
        raise ApprovalError(f"{manager['name']} ({manager['role']}) is not allowed to {PERMISSIONS[permission].lower()}.")
    return Approval(name=manager["name"], username=manager["username"], permission=permission)


def approver_name(db, approved_by, manager_code=None, permission: str | None = None) -> str:
    """Used INSIDE the bill and day services: once logins are on, only a real Approval is accepted."""
    if isinstance(approved_by, Approval):
        if permission and approved_by.permission != permission:
            raise ApprovalError("That approval was for something else.")
        return approved_by.name
    if logins_on(db):
        raise ApprovalError("This needs a manager's approval (their username and PIN).")
    return check_approval(approved_by, manager_code)


# ---------------------------------------------------------------- command line: create the first admin without the app
def _cli() -> None:                                         # python -m app.staff create-admin
    import argparse
    import getpass

    from .db import get_db
    parser = argparse.ArgumentParser(description="Urban Tandoor staff accounts")
    sub = parser.add_subparsers(dest="cmd", required=True)
    make = sub.add_parser("create-admin", help="create an admin account (works even when accounts exist)")
    make.add_argument("--username", required=True)
    make.add_argument("--name", required=True)
    sub.add_parser("list", help="list staff accounts")
    reset = sub.add_parser("reset-pin", help="set a new PIN for someone (e.g. a locked-out admin)")
    reset.add_argument("--username", required=True)
    args = parser.parse_args()
    db = get_db()
    try:
        if args.cmd == "list":
            for u in list_users(db):
                print(f"{u['username']:<20} {u['name']:<24} {u['role']:<8} {'active' if u['active'] else 'inactive'}")
            return
        pin = getpass.getpass("New PIN: ")
        if pin != getpass.getpass("Same PIN again: "):
            raise SystemExit("The two PINs are different. Nothing changed.")
        if args.cmd == "create-admin":
            u = create_user(db, username=args.username, name=args.name, role="admin", pin=pin, by="command line")
            print(f"Created admin {u['username']} ({u['name']}).")
        else:
            set_pin(db, args.username, pin, by="command line")
            db[USERS].update_one({"_id": args.username.lower()}, {"$set": {"active": True}})
            print(f"New PIN set for {args.username}; the account is unlocked.")
    except StaffError as exc:
        raise SystemExit(str(exc))


if __name__ == "__main__":
    _cli()
