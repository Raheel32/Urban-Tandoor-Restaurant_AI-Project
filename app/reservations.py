"""
TABLES & RESERVATIONS - every rule about tables and bookings, in ONE place.

Shared by the API (/tables, /reservations), the chatbot (check_tables, review_booking, confirm_booking ...) and the staff app.

    availability ──► create ──► BOOKED ──seat──► SEATED ──clear table──► COMPLETED
                                  │                ▲
                                  ├─cancel─► CANCELLED   (reason; guests only their own, only while BOOKED)
                                  └─late───► NO_SHOW     (automatic after the grace period, or by staff)
    walk-in ─────────────────────────────────────┘

HOW DOUBLE BOOKING IS MADE IMPOSSIBLE: slot locks
  Every table's time is cut into 15-minute slots. A booking inserts one document per slot it needs into `table_slots`,
  with _id = "UTG-KHI-001:T07|2026-12-12T19:30". MongoDB never allows two documents with the same _id, so if ANY slot is
  already taken the insert fails and the booking takes nothing. Two customers can never hold the same table at the same
  time, even if they press "confirm" at the same moment. Cancelling, a no-show or clearing the table deletes the slots.

HOW NO-SHOWS HAPPEN WITHOUT A BACKGROUND JOB: lazy expiry
  Every time anyone looks at tables or books (chat, staff screen, API), expire_no_shows() first marks bookings that are
  later than the grace period as NO_SHOW and frees their tables. No scheduler to run or forget.

Tables come from the branch data (Tables, Seats) the first time ensure_tables() runs; staff can then edit them.
"""
import logging
import secrets
from datetime import date as date_cls
from datetime import datetime, timedelta

from pymongo.errors import BulkWriteError, DuplicateKeyError

from chatbot.clock import PKT, now_pkt
from . import activity
from . import table_access
from . import config
from .common import branch_names, find_branch, iso
from .numbering import insert_numbered
from .orders import mask_phone, normalize_phone

log = logging.getLogger(__name__)

TABLES, RESERVATIONS, SLOTS = "tables", "reservations", "table_slots"
LOCK_MINUTES = 15                                       # size of one slot lock
SLOT_FMT = "%Y-%m-%dT%H:%M"

BOOKED, SEATED, COMPLETED, NO_SHOW, CANCELLED = "BOOKED", "SEATED", "COMPLETED", "NO_SHOW", "CANCELLED"
STATUSES = (BOOKED, SEATED, COMPLETED, NO_SHOW, CANCELLED)
TRANSITIONS = {BOOKED: {SEATED, NO_SHOW, CANCELLED}, SEATED: {COMPLETED}}
STATUS_TEXT = {BOOKED: "Confirmed", SEATED: "Seated", COMPLETED: "Completed", NO_SHOW: "Missed (no-show)",
               CANCELLED: "Cancelled"}

BLOCKED = "This mobile number cannot book online at the moment. The problem is the number, not the day or time. Please call the restaurant"


class ReservationError(Exception):
    """A rule was broken. The message can be shown to a guest or staff member as it is."""

    def __init__(self, message: str, status: int = 422, alternatives: list | None = None):
        super().__init__(message)
        self.status = status
        self.alternatives = alternatives or []


# ------------------------------------------------------------------ small helpers
def _parse_iso(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _floor(dt: datetime) -> datetime:
    return dt.replace(minute=dt.minute - dt.minute % LOCK_MINUTES, second=0, microsecond=0)


def _slots(start: datetime, end: datetime) -> list:
    """15-minute slot names from start up to (not including) end."""
    out, t = [], _floor(start)
    while t < end:
        out.append(t.strftime(SLOT_FMT))
        t += timedelta(minutes=LOCK_MINUTES)
    return out


def stay_minutes(party: int, chosen=None) -> int:
    """How long the table is theirs. The guest may choose one of RES_STAY_CHOICES (60 / 90 / 120); otherwise it depends on
    the group size (RES_STAY_MINUTES: up to 2 guests, 3-4, 5 or more)."""
    if chosen not in (None, "", 0):
        try:
            minutes = int(chosen)
        except (TypeError, ValueError):
            minutes = -1
        if minutes not in config.RES_STAY_CHOICES:
            choices = " / ".join(str(m) for m in config.RES_STAY_CHOICES)
            raise ReservationError(f"A table can be booked for {choices} minutes.")
        return minutes
    two, four, more = (tuple(config.RES_STAY_MINUTES) + (120, 120, 120))[:3]
    return two if party <= 2 else four if party <= 4 else more


def table_id(branch_id: str, table_no: int) -> str:
    return f"{branch_id}:T{int(table_no):02d}"


def _table_names(nos) -> str:
    return " + ".join(f"Table {n}" for n in nos)


# ------------------------------------------------------------------ tables
def plan_seats(tables: int, seats: int) -> list:
    """Split a branch's seats over its tables in even sizes, bigger tables last: 112 seats / 24 tables -> 16 x 4 + 8 x 6."""
    if tables <= 0:
        return []
    base = max(2, (seats // tables) // 2 * 2) if seats else 4
    sizes = [base] * tables
    extra = max(0, (seats or 0) - base * tables)
    i = tables - 1
    while extra >= 2 and i >= 0:
        sizes[i] += 2
        extra -= 2
        i -= 1
    if extra:
        sizes[-1] += extra
    return sizes


def ensure_tables(db, now_fn=now_pkt) -> int:
    """Create the tables of every branch that has none yet (from its Tables and Seats). Never changes existing tables."""
    created, now = 0, iso(now_fn())
    for branch in db["branches"].find({}, {"tables": 1, "seats": 1}):
        if db[TABLES].find_one({"branch_id": branch["_id"]}, {"_id": 1}):
            continue
        for no, seats in enumerate(plan_seats(int(branch.get("tables") or 0), int(branch.get("seats") or 0)), start=1):
            tid = table_id(branch["_id"], no)
            db[TABLES].update_one({"_id": tid}, {"$setOnInsert": {
                "table_id": tid, "branch_id": branch["_id"], "table_no": no, "label": f"Table {no}", "seats": seats,
                "area": "Main hall", "active": True, "created_at": now, "updated_at": now}}, upsert=True)
            created += 1
    if created:
        log.info("Created %d tables from the branch data.", created)
    return created


def list_tables(db, branch_id: str, active_only: bool = False) -> list:
    query = {"branch_id": branch_id, **({"active": True} if active_only else {})}
    return [{k: v for k, v in t.items() if k != "_id"} for t in db[TABLES].find(query).sort("table_no", 1)]


def update_table(db, tid: str, *, seats=None, label=None, area=None, active=None, by: str = "staff", now_fn=now_pkt) -> dict:
    table = db[TABLES].find_one({"_id": tid})
    if table is None:
        raise ReservationError(f"Table {tid} was not found.", 404)
    changes: dict = {}
    if seats is not None:
        if not 1 <= int(seats) <= 30:
            raise ReservationError("A table has 1 to 30 seats.")
        changes["seats"] = int(seats)
    if label is not None:
        changes["label"] = " ".join(str(label).split())[:40] or table["label"]
    if area is not None:
        changes["area"] = " ".join(str(area).split())[:40] or "Main hall"
    if active is not None:
        if active is False and db[SLOTS].find_one({"table_id": tid, "slot": {"$gte": _floor(now_fn()).strftime(SLOT_FMT)}}):
            raise ReservationError("This table has bookings coming up. Move or cancel them before taking the table out of use.", 409)
        changes["active"] = bool(active)
    if changes:
        changes["updated_at"] = iso(now_fn())
        db[TABLES].update_one({"_id": tid}, {"$set": changes})
        activity.log(db, "table.updated", by=by, branch_id=table["branch_id"], ref=tid,
                     detail=", ".join(f"{k}={v}" for k, v in changes.items() if k != "updated_at"))
    return {k: v for k, v in db[TABLES].find_one({"_id": tid}).items() if k != "_id"}


def add_table(db, branch_id: str, *, seats=4, area=None, by: str = "staff", now_fn=now_pkt) -> dict:
    """One more table with the next free number."""
    if db["branches"].find_one({"_id": branch_id}, {"_id": 1}) is None:
        raise ReservationError("Unknown branch.", 404)
    ensure_tables(db, now_fn)
    if not 1 <= int(seats) <= 30:
        raise ReservationError("A table has 1 to 30 seats.")
    last = db[TABLES].find_one({"branch_id": branch_id}, sort=[("table_no", -1)])
    no = (last["table_no"] if last else 0) + 1
    if no > 200:
        raise ReservationError("A branch has at most 200 tables.")
    now, tid = iso(now_fn()), table_id(branch_id, no)
    doc = {"_id": tid, "table_id": tid, "branch_id": branch_id, "table_no": no, "label": f"Table {no}", "seats": int(seats),
           "area": " ".join(str(area or "").split())[:40] or "Main hall", "active": True, "created_at": now, "updated_at": now}
    try:
        db[TABLES].insert_one(doc)
    except DuplicateKeyError:
        raise ReservationError("Somebody just added a table too. Try again.", 409)
    activity.log(db, "table.added", by=by, branch_id=branch_id, ref=tid, detail=f"{doc['label']}, {doc['seats']} seats")
    return {k: v for k, v in doc.items() if k != "_id"}


# ------------------------------------------------------------------ checking a request
def _branch(db, text) -> dict:
    if not str(text or "").strip():
        raise ReservationError(f"Which branch? We have: {branch_names(db)}.")
    branch = find_branch(db, text)
    if branch is None:
        raise ReservationError(f"Unknown branch '{text}'. We have: {branch_names(db)}.")
    if (branch.get("status") or "Active") != "Active":
        raise ReservationError(f"{branch['branch_name']} is not taking bookings right now.")
    return branch


def parse_when(date_text, time_text, now: datetime) -> datetime:
    """('2026-12-12' | 'today' | 'tomorrow', '19:30' | '7:30 pm' | '8pm') -> an aware datetime in Pakistan time."""
    d = str(date_text or "").strip().lower()
    try:
        day = now.date() if d == "today" else now.date() + timedelta(days=1) if d == "tomorrow" else date_cls.fromisoformat(d)
    except ValueError:
        raise ReservationError("Please give the date as YYYY-MM-DD, for example 2026-12-12.")
    t = str(time_text or "").strip().upper().replace(".", "")
    for fmt in ("%H:%M", "%I:%M %p", "%I:%M%p", "%I %p", "%I%p", "%H"):
        try:
            clock = datetime.strptime(t, fmt).time()
            return datetime.combine(day, clock, tzinfo=PKT)
        except ValueError:
            continue
    raise ReservationError("Please give the time like 19:30 or 7:30 pm.")


def _check_party(party_size, staff: bool, branch: dict) -> int:
    try:
        party = int(party_size)
        if party != float(party_size):
            raise ValueError
    except (TypeError, ValueError):
        raise ReservationError("How many guests? Please give a number.")
    limit = int(branch.get("seats") or 200) if staff else config.RES_MAX_PARTY
    if party < 1:
        raise ReservationError("A booking needs at least 1 guest.")
    if party > limit:
        raise ReservationError(f"For more than {limit} guests, please call the restaurant so they can arrange the space.")
    return party


def _check_time(start: datetime, now: datetime, staff: bool) -> None:
    if start.minute % config.RES_SLOT_MINUTES or start.second:
        raise ReservationError(f"Bookings start every {config.RES_SLOT_MINUTES} minutes, e.g. 19:00 or 19:30.")
    earliest = now if staff else now + timedelta(minutes=config.RES_MIN_LEAD_MINUTES)
    if start < now:
        raise ReservationError("That time has already passed. Please choose a later time.")
    if start < earliest:
        raise ReservationError(f"Please book at least {config.RES_MIN_LEAD_MINUTES} minutes ahead. "
                               "For right now, just walk in or call the restaurant.")
    if start > now + timedelta(days=config.RES_MAX_DAYS_AHEAD):
        raise ReservationError(f"Bookings can be made up to {config.RES_MAX_DAYS_AHEAD} days ahead.")


def _check_guest(name, phone, phone_required: bool) -> dict:
    clean_name = " ".join(str(name or "").split())
    if not (2 <= len(clean_name) <= 60) or not any(ch.isalpha() for ch in clean_name):
        raise ReservationError("Please give the guest's name (2 to 60 characters).")
    clean_phone = normalize_phone(phone) if phone else None
    if phone and clean_phone is None:
        raise ReservationError("That phone number does not look right. Please give a Pakistani mobile number such as 0300 1234567.")
    if phone_required and clean_phone is None:
        raise ReservationError("A mobile number is needed for a booking, so the restaurant can reach the guest.")
    return {"name": clean_name, "phone": clean_phone}


def guest_no_shows(db, phone: str | None, now: datetime) -> int:
    if not phone:
        return 0
    return db[RESERVATIONS].count_documents({"guest.phone": phone, **_no_shows(now)})


def _no_shows(now: datetime) -> dict:
    """The no-shows that count: the last 90 days, without the ones staff have forgiven."""
    return {"status": NO_SHOW, "start": {"$gte": iso(now - timedelta(days=90))}, "forgiven": {"$exists": False}}


def is_blocked(db, phone: str | None, now: datetime) -> bool:
    """Too many no-shows to book online. RES_NO_SHOW_LIMIT=0 switches the rule off."""
    return config.RES_NO_SHOW_LIMIT > 0 and guest_no_shows(db, phone, now) >= config.RES_NO_SHOW_LIMIT


def blocked_numbers(db, branch_id: str, now_fn=now_pkt) -> list:
    """For staff: the numbers that cannot book online and missed at least one booking at this branch, latest first.
    No-shows count at both branches together, as in the rule itself."""
    now, found = now_fn(), {}
    phones = db[RESERVATIONS].distinct("guest.phone", {"branch_id": branch_id, **_no_shows(now)})
    for r in db[RESERVATIONS].find({"guest.phone": {"$in": [p for p in phones if p]}, **_no_shows(now)}).sort("start", -1):
        row = found.setdefault(r["guest"]["phone"], {"phone": r["guest"]["phone"], "name": r["guest"]["name"], "missed": []})
        row["missed"].append({"no": r["_id"], "date": r["date"], "time": r["time"], "branch": r["branch_name"]})
    return [r for r in found.values() if 0 < config.RES_NO_SHOW_LIMIT <= len(r["missed"])]


def allow_online_booking(db, phone, *, branch_id: str | None = None, by: str = "staff", now_fn=now_pkt) -> int:
    """Staff trust this guest again: the earlier no-shows stay in the list, but no longer count. A new one counts again."""
    phone, now = normalize_phone(phone) if phone else None, now_fn()
    result = db[RESERVATIONS].update_many({"guest.phone": phone, **_no_shows(now)}, {"$set": {"forgiven": {"by": by, "at": iso(now)}}}) \
        if phone else None
    if not result or not result.modified_count:
        raise ReservationError("This number is not blocked.", 409)
    activity.log(db, "reservation.unblocked", by=by, branch_id=branch_id, ref=phone, now=now,
                 detail=f"{result.modified_count} missed bookings no longer count")
    return result.modified_count


# ------------------------------------------------------------------ which tables are free
def _sitting_now(db, branch_id: str, now: datetime) -> set:
    """Tables where guests sit whom nobody seated on the Floor screen: they ordered by QR code, so no time is locked for them.
    An order that was forgotten (older than 6 hours) no longer counts."""
    from .orders import OPEN_STATUSES
    mine = {"reservation_no": {"$exists": False}, "created_at": {"$gte": iso(now - timedelta(hours=6))}}
    rows = db["orders"].find({"branch_id": branch_id, "order_type": "dine_in", "status": {"$in": list(OPEN_STATUSES)}, **mine},
                             {"table_no": 1})
    nos = {o["table_no"] for o in rows if o.get("table_no")} | table_access.unpaid_tables(db, branch_id, mine)
    return {table_id(branch_id, no) for no in nos}


def _stay_until(now: datetime) -> datetime:
    """Nobody knows when those guests will leave: their table is not promised to anybody for the longest usual stay."""
    return now + timedelta(minutes=max(config.RES_STAY_MINUTES) + config.RES_GAP_MINUTES)


def _busy_for_booking(db, branch_id: str, start: datetime, end: datetime, now: datetime) -> set:
    return _busy(db, branch_id, start, end) | (_sitting_now(db, branch_id, now) if start < _stay_until(now) else set())


def _busy(db, branch_id: str, start: datetime, end: datetime) -> set:
    """Table ids with any slot taken between start and end."""
    query = {"branch_id": branch_id, "slot": {"$gte": _floor(start).strftime(SLOT_FMT), "$lt": end.strftime(SLOT_FMT)}}
    return {s["table_id"] for s in db[SLOTS].find(query, {"table_id": 1})}


def _in_use_by_orders(db, branch_id: str) -> set:
    """Tables with an open dine-in order that was not seated through a booking (e.g. a walk-in who ordered in the chat)."""
    from .orders import OPEN_STATUSES
    query = {"branch_id": branch_id, "order_type": "dine_in", "status": {"$in": list(OPEN_STATUSES)},
             "reservation_no": {"$exists": False}}
    nos = {o["table_no"] for o in db["orders"].find(query, {"table_no": 1}) if o.get("table_no")}
    return {table_id(branch_id, no) for no in nos | table_access.unpaid_tables(db, branch_id)}


def _choose(tables: list, busy: set, party: int) -> list | None:
    """The smallest free table that fits; otherwise the fewest NEIGHBOURING free tables (up to 6) joined together."""
    free = [t for t in tables if t.get("active", True) and t["table_id"] not in busy]
    single = [t for t in free if t["seats"] >= party]
    if single:
        return [min(single, key=lambda t: (t["seats"], t["table_no"]))]
    for size in range(2, 7):
        groups = [free[i:i + size] for i in range(len(free) - size + 1)]
        groups = [g for g in groups
                  if all(g[k + 1]["table_no"] == g[k]["table_no"] + 1 for k in range(size - 1))
                  and sum(t["seats"] for t in g) >= party]
        if groups:
            return min(groups, key=lambda g: (sum(t["seats"] for t in g), g[0]["table_no"]))
    return None


def _given(tables: list, busy: set, party: int, table_nos) -> list:
    """Staff picked the table(s) themselves: check they exist, are in use, free, and seat the party."""
    by_no = {t["table_no"]: t for t in tables}
    picked = []
    for n in table_nos:
        t = by_no.get(int(n))
        if t is None or not t.get("active", True):
            raise ReservationError(f"Table {n} does not exist or is not in use.")
        if t["table_id"] in busy:
            raise ReservationError(f"Table {n} is not free at that time.", 409)
        picked.append(t)
    if sum(t["seats"] for t in picked) < party:
        raise ReservationError(f"{_table_names(table_nos)} seat {sum(t['seats'] for t in picked)}, not {party}.")
    return picked


def _check_open(db, branch: dict, start: datetime, stay: int, staff: bool, now_fn) -> None:
    """Customers book only while the branch is open, with the table free again by closing time (app/hours.py).
    Staff may still book outside the hours (a private event, a late group they agreed to)."""
    if staff:
        return
    from .hours import HoursError, check_booking
    try:
        check_booking(db, branch["_id"], branch["branch_name"], start, start + timedelta(minutes=stay), now_fn=now_fn)
    except HoursError as exc:
        raise ReservationError(str(exc), exc.status)


def _alternatives(db, branch: dict, start: datetime, party: int, now: datetime, staff: bool, tables: list,
                  stay: int | None = None) -> list:
    """Up to 4 other start times on the same day, nearest first, when a table for this party is free."""
    found = []
    hold = timedelta(minutes=(stay or stay_minutes(party)) + config.RES_GAP_MINUTES)
    for k in range(1, 9):
        for sign in (-1, 1):
            t = start + timedelta(minutes=sign * k * config.RES_SLOT_MINUTES)
            if t.date() != start.date():
                continue
            try:
                _check_time(t, now, staff)
                _check_open(db, branch, t, stay or stay_minutes(party), staff, lambda: now)
            except ReservationError:
                continue
            if _choose(tables, _busy_for_booking(db, branch["_id"], t, t + hold, now), party):
                found.append(t)
            if len(found) >= 4:
                return [x.strftime("%H:%M") for x in sorted(found)]
    return [x.strftime("%H:%M") for x in sorted(found)]


def availability(db, *, branch, date, time, party_size, stay_minutes_wanted=None, staff: bool = False,
                 now_fn=now_pkt) -> dict:
    """Is there a table for this party at this time? If not, which nearby times work?"""
    b = _branch(db, branch)
    expire_no_shows(db, now_fn, b["_id"])
    now = now_fn()
    start = parse_when(date, time, now)
    party = _check_party(party_size, staff, b)
    _check_time(start, now, staff)
    stay = stay_minutes(party, stay_minutes_wanted)
    tables = list_tables(db, b["_id"], active_only=True)
    result = {"branch": b["branch_name"], "date": start.date().isoformat(), "time": start.strftime("%H:%M"),
              "party_size": party, "stay_minutes": stay}
    try:
        _check_open(db, b, start, stay, staff, now_fn)
    except ReservationError as exc:
        return {**result, "available": False, "closed": str(exc),
                "alternatives": _alternatives(db, b, start, party, now, staff, tables, stay)}
    chosen = _choose(tables, _busy_for_booking(db, b["_id"], start, start + timedelta(minutes=stay + config.RES_GAP_MINUTES), now),
                     party)
    result = {"branch": b["branch_name"], "date": start.date().isoformat(), "time": start.strftime("%H:%M"),
              "party_size": party, "stay_minutes": stay, "available": bool(chosen)}
    if chosen:
        result["tables"] = _table_names(t["table_no"] for t in chosen)
    else:
        result["alternatives"] = _alternatives(db, b, start, party, now, staff, tables, stay)
    return result


def free_times(db, *, branch, date, party_size, now_fn=now_pkt) -> dict:
    """Every start time on this day with a free table for the party, for the website's booking form. The same rules as a
    booking (hours, notice, group size, cleaning time), but with the day's hours and bookings read ONCE instead of per time."""
    from .hours import _parse, get_hours, shifts
    b = _branch(db, branch)
    now = now_fn()
    day = parse_when(date, "00:00", now)
    party = _check_party(party_size, False, b)
    stay = timedelta(minutes=stay_minutes(party))
    hold = stay + timedelta(minutes=config.RES_GAP_MINUTES)
    tables = list_tables(db, b["_id"], active_only=True)
    h = get_hours(db, b["_id"])
    periods, closed_until = shifts(h, day, 2), _parse((h.get("closed_now") or {}).get("until"))
    taken: dict = {}                                       # 15-minute slot -> the tables taken then
    query = {"branch_id": b["_id"], "slot": {"$gte": day.strftime(SLOT_FMT), "$lt": (day + timedelta(days=1) + hold).strftime(SLOT_FMT)}}
    for s in db[SLOTS].find(query, {"table_id": 1, "slot": 1}):
        taken.setdefault(s["slot"], set()).add(s["table_id"])
    sitting, until = _sitting_now(db, b["_id"], now), _stay_until(now)
    times, start = [], day
    while start.date() == day.date():
        open_then = any(s <= start and start + stay <= e for s, e in periods) and not (closed_until and start < closed_until)
        try:
            _check_time(start, now, False)
        except ReservationError:
            open_then = False
        if open_then and _choose(tables, set().union(sitting if start < until else set(),
                                                     *(taken.get(x, set()) for x in _slots(start, start + hold))), party):
            times.append(start.strftime("%H:%M"))
        start += timedelta(minutes=config.RES_SLOT_MINUTES)
    return {"branch": b["branch_name"], "date": day.date().isoformat(), "party_size": party, "times": times,
            "max_party": config.RES_MAX_PARTY, "last_date": (now + timedelta(days=config.RES_MAX_DAYS_AHEAD)).date().isoformat()}


def _offered(tables: list, busy: set, party: int) -> set:
    """Which tables a GUEST may pick: free ones of the best-fitting size, or of the next size when those are taken. So two
    guests do not take a table for six while a smaller one is free (the same rule as for staff in table_options)."""
    for size in sorted({t["seats"] for t in tables if t["seats"] >= party}):
        free = {t["table_no"] for t in tables if t["seats"] == size and t["table_id"] not in busy}
        if free:
            return free
    return set()


def _check_guest_choice(tables: list, busy: set, party: int, table_nos) -> None:
    if len(table_nos) != 1 or int(table_nos[0]) not in _offered(tables, busy, party):
        raise ReservationError(f"Table {table_nos[0]} is not free for {party} at that time. Please choose another table.", 409)


def table_map(db, *, branch, date, time, party_size, now_fn=now_pkt) -> dict:
    """For the guests' table map: every table in use with its state at that time. No names, no booking numbers."""
    b = _branch(db, branch)
    expire_no_shows(db, now_fn, b["_id"])
    now = now_fn()
    start, party = parse_when(date, time, now), _check_party(party_size, False, b)
    _check_time(start, now, False)
    stay = stay_minutes(party)
    _check_open(db, b, start, stay, False, now_fn)
    tables = list_tables(db, b["_id"], active_only=True)
    busy = _busy_for_booking(db, b["_id"], start, start + timedelta(minutes=stay + config.RES_GAP_MINUTES), now)
    offered = _offered(tables, busy, party)

    def state(t):
        return ("free" if t["table_no"] in offered else "taken" if t["table_id"] in busy
                else "small" if t["seats"] < party else "bigger")
    return {"branch": b["branch_name"], "date": start.date().isoformat(), "time": start.strftime("%H:%M"), "party_size": party,
            "stay_minutes": stay, "available": bool(_choose(tables, busy, party)),
            "joined": not offered and bool(_choose(tables, busy, party)),              # big group: we join tables for them
            "tables": [{"table_no": t["table_no"], "label": t["label"], "seats": t["seats"], "area": t.get("area") or "Main hall",
                        "state": state(t)} for t in tables]}


def _joined_options(tables: list, busy: set, party: int, limit: int = 8) -> list:
    """Every way to seat the party on 2 to 6 NEIGHBOURING free tables: fewest tables first, then fewest spare seats."""
    free = [t for t in tables if t.get("active", True) and t["table_id"] not in busy]
    out: list = []
    for size in range(2, 7):
        for i in range(len(free) - size + 1):
            group = free[i:i + size]
            if all(group[k + 1]["table_no"] == group[k]["table_no"] + 1 for k in range(size - 1)) \
                    and sum(t["seats"] for t in group) >= party:
                out.append(group)
        if out:
            break                                      # the fewest tables that work; no need to offer bigger joins
    out.sort(key=lambda g: (sum(t["seats"] for t in g), g[0]["table_no"]))
    return out[:limit]


def table_options(db, *, branch, party_size, date=None, time=None, now_fn=now_pkt) -> dict:
    """For staff: the FREE tables that suit this party, so they can pick one.

    Shows the tables of the best-fitting size only (4 guests -> 4-seat tables, 5 or 6 guests -> 6-seat tables). If every
    table of that size is taken, the next size up is shown and `best_fit` is False. If no single table seats the party,
    groups of neighbouring tables are offered in `joined`.
    Without date/time the question is "right now" (walk-ins); otherwise it is for a booking at that date and time."""
    b = _branch(db, branch)
    expire_no_shows(db, now_fn, b["_id"])
    now = now_fn()
    party = _check_party(party_size, True, b)
    if date is None and time is None:
        start, busy_extra = now, _in_use_by_orders(db, b["_id"])
    else:
        start = parse_when(date, time, now)
        _check_time(start, now, staff=True)
        busy_extra = _sitting_now(db, b["_id"], now) if start < _stay_until(now) else set()
    stay = stay_minutes(party)
    busy = _busy(db, b["_id"], start, start + timedelta(minutes=stay + config.RES_GAP_MINUTES)) | busy_extra
    tables = list_tables(db, b["_id"], active_only=True)
    sizes = sorted({t["seats"] for t in tables if t["seats"] >= party})
    result = {"branch": b["branch_name"], "party_size": party, "stay_minutes": stay,
              "when": "now" if date is None and time is None else f"{start:%Y-%m-%d %H:%M}",
              "best_size": sizes[0] if sizes else None, "size": None, "best_fit": False, "tables": [], "joined": []}
    for size in sizes:
        free = [t for t in tables if t["seats"] == size and t["table_id"] not in busy]
        if free:
            result.update(size=size, best_fit=size == sizes[0], tables=free)
            return result
    result["joined"] = [{"table_nos": [t["table_no"] for t in g], "seats": sum(t["seats"] for t in g)}
                        for g in _joined_options(tables, busy, party)]
    return result


# ------------------------------------------------------------------ slot locks
def _lock(db, branch_id: str, table_ids: list, start: datetime, end: datetime, hold: str) -> bool:
    docs = [{"_id": f"{tid}|{s}", "table_id": tid, "branch_id": branch_id, "slot": s, "hold": hold}
            for tid in table_ids for s in _slots(start, end)]
    if not docs:
        return True
    try:
        db[SLOTS].insert_many(docs, ordered=True)
        return True
    except (BulkWriteError, DuplicateKeyError):
        db[SLOTS].delete_many({"hold": hold})               # give back the slots this attempt did get
        return False


def _release_slots(db, reservation_no: str, from_dt: datetime | None = None) -> None:
    query: dict = {"reservation_no": reservation_no}
    if from_dt is not None:
        query["slot"] = {"$gte": _floor(from_dt).strftime(SLOT_FMT)}
    db[SLOTS].delete_many(query)


# ------------------------------------------------------------------ booking
def prepare_booking(db, *, branch, date, time, party_size, guest_name=None, phone=None, note=None, table_nos=None,
                    stay_minutes_wanted=None, staff: bool = False, now_fn=now_pkt) -> dict:
    """Check everything and pick the table(s), WITHOUT writing anything. Used for the review step and by create_reservation."""
    b = _branch(db, branch)
    expire_no_shows(db, now_fn, b["_id"])
    now = now_fn()
    start = parse_when(date, time, now)
    party = _check_party(party_size, staff, b)
    _check_time(start, now, staff)
    guest = _check_guest(guest_name, phone, phone_required=True)
    if not staff and is_blocked(db, guest["phone"], now):          # why it is blocked is only for staff (Reservations screen)
        raise ReservationError(BLOCKED + (f" ({config.RESTAURANT_PHONE})" if config.RESTAURANT_PHONE else "")
                               + ". The staff can book it for you.", 403)
    if not staff:                                    # abuse protection: upcoming bookings per phone (docs/PROTECTION.md)
        from .abuse import LimitReached, check_new_booking
        try:
            check_new_booking(db, phone=guest["phone"], now_fn=now_fn)
        except LimitReached as exc:
            raise ReservationError(str(exc), 429)
    stay = stay_minutes(party, stay_minutes_wanted)
    _check_open(db, b, start, stay, staff, now_fn)
    hold_until = start + timedelta(minutes=stay + config.RES_GAP_MINUTES)
    tables = list_tables(db, b["_id"], active_only=True)
    busy = _busy_for_booking(db, b["_id"], start, hold_until, now)
    if table_nos and not staff:                      # a guest picked a table on the map: only the ones the map offers
        _check_guest_choice(tables, busy, party, table_nos)
    chosen = _given(tables, busy, party, table_nos) if table_nos else _choose(tables, busy, party)
    if not chosen:
        alternatives = _alternatives(db, b, start, party, now, staff, tables, stay)
        hint = f" Free times that day: {', '.join(alternatives)}." if alternatives else " Please try another day."
        if staff:
            hint += " Staff can also pick the tables themselves."
        raise ReservationError(f"Sorry, no table for {party} is free at {start:%H:%M} on {start:%a %d %b}.{hint}",
                               409, alternatives)
    return {"branch_id": b["_id"], "branch_name": b["branch_name"], "date": start.date().isoformat(),
            "time": start.strftime("%H:%M"), "start": iso(start), "end": iso(start + timedelta(minutes=stay)),
            "hold_until": iso(hold_until), "stay_minutes": stay, "party_size": party,
            "table_ids": [t["table_id"] for t in chosen], "table_nos": [t["table_no"] for t in chosen],
            "guest": guest, "note": " ".join(str(note or "").split())[:200] or None}


def _save(db, doc: dict, hold: str, now: datetime) -> dict:
    for key in ("session_id", "client_key"):              # leave these OUT when empty: the unique index skips missing keys
        if doc.get(key) is None:
            doc.pop(key, None)
    try:
        insert_numbered(db, RESERVATIONS, doc, counter="reservations", prefix="RES", year=now.year,
                        number_field="reservation_no", error_cls=lambda msg: ReservationError(msg, 503))
    except DuplicateKeyError:
        db[SLOTS].delete_many({"hold": hold})              # the same request won a moment ago; give our slots back
        return public(db[RESERVATIONS].find_one({"client_key": doc["client_key"]}))
    except Exception:
        db[SLOTS].delete_many({"hold": hold})
        raise
    db[SLOTS].update_many({"hold": hold}, {"$set": {"reservation_no": doc["reservation_no"]}})
    return public(doc)


def create_reservation(db, *, source: str = "api", by: str = "guest", session_id: str | None = None,
                       client_key: str | None = None, staff: bool = False, now_fn=now_pkt, **details) -> dict:
    """Check, lock the table(s), number and save a booking (status BOOKED)."""
    if client_key:
        existing = db[RESERVATIONS].find_one({"client_key": client_key})
        if existing:
            return public(existing)
    for _ in range(3):                                     # a table may be taken between checking and locking: re-pick
        draft = prepare_booking(db, staff=staff, now_fn=now_fn, **details)
        hold = secrets.token_hex(8)
        if _lock(db, draft["branch_id"], draft["table_ids"], _parse_iso(draft["start"]), _parse_iso(draft["hold_until"]), hold):
            break
        if details.get("table_nos"):
            raise ReservationError("That table was just booked by someone else. Please choose another.", 409)
    else:
        raise ReservationError("Tables are being booked right now. Please try again in a moment.", 409)
    now = now_fn()
    doc = {**draft, "status": BOOKED, "order_nos": [], "source": source, "session_id": session_id, "client_key": client_key,
           "status_history": [{"status": BOOKED, "at": iso(now), "by": by, "note": f"booked via {source}"}],
           "created_at": iso(now), "updated_at": iso(now)}
    saved = _save(db, doc, hold, now)
    log.info("Reservation %s: %s, %s %s, party %s, %s", saved["reservation_no"], saved["branch_id"], saved["date"],
             saved["time"], saved["party_size"], _table_names(saved["table_nos"]))
    activity.log(db, "reservation.booked", by=by, branch_id=saved["branch_id"], ref=saved["reservation_no"], now=now,
                 detail=f"{saved['date']} {saved['time']}, {saved['party_size']} guests, {_table_names(saved['table_nos'])} "
                        f"(via {source})")
    return saved


def seat_walk_in(db, *, branch, party_size, guest_name=None, phone=None, table_nos=None, note=None, by: str = "staff",
                 now_fn=now_pkt) -> dict:
    """Guests without a booking: find (or use the chosen) free table(s) for their whole stay and seat them now."""
    b = _branch(db, branch)
    expire_no_shows(db, now_fn, b["_id"])
    now = now_fn()
    party = _check_party(party_size, True, b)
    guest = _check_guest(guest_name or "Walk-in guest", phone, phone_required=False)
    stay = stay_minutes(party)
    hold_until = now + timedelta(minutes=stay + config.RES_GAP_MINUTES)
    tables = list_tables(db, b["_id"], active_only=True)
    busy = _busy(db, b["_id"], now, hold_until) | _in_use_by_orders(db, b["_id"])
    chosen = _given(tables, busy, party, table_nos) if table_nos else _choose(tables, busy, party)
    if not chosen:
        raise ReservationError(f"No table for {party} is free for the next {stay} minutes. "
                               "Pick a table yourself if guests will leave before the next booking.", 409)
    hold = secrets.token_hex(8)
    if not _lock(db, b["_id"], [t["table_id"] for t in chosen], now, hold_until, hold):
        raise ReservationError("That table was just taken. Please try again.", 409)
    doc = {"branch_id": b["_id"], "branch_name": b["branch_name"], "date": now.date().isoformat(), "time": now.strftime("%H:%M"),
           "start": iso(now), "end": iso(now + timedelta(minutes=stay)), "hold_until": iso(hold_until),
           "stay_minutes": stay, "party_size": party, "table_ids": [t["table_id"] for t in chosen],
           "table_nos": [t["table_no"] for t in chosen], "guest": guest, "note": " ".join(str(note or "").split())[:200] or None,
           "status": SEATED, "seated_at": iso(now), "order_nos": [], "source": "walk_in",
           "status_history": [{"status": SEATED, "at": iso(now), "by": by, "note": "walk-in"}],
           "created_at": iso(now), "updated_at": iso(now)}
    saved = _save(db, doc, hold, now)
    activity.log(db, "reservation.walk_in", by=by, branch_id=saved["branch_id"], ref=saved["reservation_no"], now=now,
                 detail=f"{party} guests at {_table_names(saved['table_nos'])}")
    return saved


# ------------------------------------------------------------------ changing the status
def change_status(db, reservation_no: str, new_status: str, *, by: str = "staff", reason: str | None = None,
                  now_fn=now_pkt) -> dict:
    res = db[RESERVATIONS].find_one({"_id": reservation_no})
    if res is None:
        raise ReservationError(f"Reservation {reservation_no} was not found.", 404)
    current = res["status"]
    if new_status not in STATUSES:
        raise ReservationError(f"Unknown status '{new_status}'. Use one of: {', '.join(STATUSES)}.")
    if new_status not in TRANSITIONS.get(current, set()):
        raise ReservationError(f"Reservation {reservation_no} is '{STATUS_TEXT[current]}', so it cannot be changed to "
                               f"{new_status}.", 409)
    reason = " ".join(str(reason or "").split())[:200] or None
    if new_status == CANCELLED and not reason:
        raise ReservationError("Please give a reason to cancel the booking.")

    now = now_fn()
    start = _parse_iso(res["start"])
    to_set: dict = {"status": new_status, "updated_at": iso(now)}
    hold = None
    if new_status == SEATED:
        if now < start - timedelta(minutes=config.RES_RESERVED_SOON_MINUTES):
            raise ReservationError(f"This booking is for {start:%a %d %b at %H:%M}; it can be seated from "
                                   f"{start - timedelta(minutes=config.RES_RESERVED_SOON_MINUTES):%H:%M}.", 409)
        if now < start:                                    # early: the table must be free from now until the booking
            hold = secrets.token_hex(8)
            if not _lock(db, res["branch_id"], res["table_ids"], now, start, hold):
                raise ReservationError(f"{_table_names(res['table_nos'])} is still in use until {start:%H:%M}. "
                                       "Seat them a little later.", 409)
        to_set["seated_at"] = iso(now)
    if new_status == COMPLETED:
        to_set["ended_at"] = iso(now)
    entry = {"status": new_status, "at": iso(now), "by": " ".join(str(by or "staff").split())[:60]}
    if reason:
        entry["note"] = reason
    result = db[RESERVATIONS].update_one({"_id": reservation_no, "status": current},
                                         {"$set": to_set, "$push": {"status_history": entry}})
    if result.modified_count != 1:
        if hold:
            db[SLOTS].delete_many({"hold": hold})
        raise ReservationError(f"Reservation {reservation_no} was just changed by someone else. Refresh and try again.", 409)

    if hold:
        db[SLOTS].update_many({"hold": hold}, {"$set": {"reservation_no": reservation_no}})
    if new_status == COMPLETED:
        _release_slots(db, reservation_no, from_dt=now)    # guests left: the rest of their time is free again
        for no in res["table_nos"]:                        # and their table PIN stops working
            try:
                table_access.new_pin(db, res["branch_id"], no, by=entry["by"], why=f"{reservation_no} cleared", now_fn=now_fn)
            except table_access.TableError:                # the table was taken out of use meanwhile
                pass
    if new_status in (CANCELLED, NO_SHOW):
        _release_slots(db, reservation_no)
    activity.log(db, "reservation.status", by=entry["by"], branch_id=res["branch_id"], ref=reservation_no, now=now,
                 detail=f"{current} -> {new_status}" + (f": {reason}" if reason else ""))
    return get_reservation(db, reservation_no)


def expire_no_shows(db, now_fn=now_pkt, branch_id: str | None = None) -> list:
    """Bookings later than the grace period become NO_SHOW and their tables are freed. Safe to call any time."""
    cutoff = now_fn() - timedelta(minutes=config.RES_GRACE_MINUTES)
    query = {"status": BOOKED, "start": {"$lt": iso(cutoff)}, **({"branch_id": branch_id} if branch_id else {})}
    expired = []
    for res in list(db[RESERVATIONS].find(query, {"_id": 1})):
        try:
            change_status(db, res["_id"], NO_SHOW, by="system", now_fn=now_fn,
                          reason=f"Did not arrive within {config.RES_GRACE_MINUTES} minutes")
            expired.append(res["_id"])
        except ReservationError:
            pass                                           # someone seated or cancelled it a moment ago
    return expired


def cancel_by_guest(db, reservation_no: str, own_reservation_nos, now_fn=now_pkt) -> dict:
    """A guest may cancel only their OWN booking (made in this chat), and only while it is BOOKED."""
    number = str(reservation_no or "").strip().upper()
    res = db[RESERVATIONS].find_one({"_id": number}) if number in set(own_reservation_nos or ()) else None
    if res is None:
        raise ReservationError("I can only cancel bookings that were made in this chat.", 404)
    if res["status"] != BOOKED:
        raise ReservationError(f"Booking {number} is '{STATUS_TEXT[res['status']]}', so it cannot be cancelled here.", 409)
    return change_status(db, number, CANCELLED, by="guest", reason="Cancelled by the guest in chat", now_fn=now_fn)


def link_order(db, order: dict) -> str | None:
    """A dine-in order for a table that has SEATED guests is attached to their booking (so bills can follow later)."""
    if order.get("order_type") != "dine_in" or not order.get("table_no"):
        return None
    tid = table_id(order["branch_id"], order["table_no"])
    res = db[RESERVATIONS].find_one({"branch_id": order["branch_id"], "status": SEATED, "table_ids": tid}, {"_id": 1})
    if res is None:
        return None
    db[RESERVATIONS].update_one({"_id": res["_id"]}, {"$addToSet": {"order_nos": order["order_no"]}})
    return res["_id"]


# ------------------------------------------------------------------ reading
def public(res: dict) -> dict:
    return {k: v for k, v in res.items() if k not in ("_id", "session_id", "client_key")}


def get_reservation(db, reservation_no: str) -> dict:
    res = db[RESERVATIONS].find_one({"_id": reservation_no})
    if res is None:
        raise ReservationError(f"Reservation {reservation_no} was not found.", 404)
    return public(res)


def list_reservations(db, *, branch_id=None, date=None, statuses=None, reservation_nos=None, limit: int = 200) -> list:
    query: dict = {}
    if branch_id:
        query["branch_id"] = branch_id
    if date:
        query["date"] = date
    if statuses:
        query["status"] = {"$in": list(statuses)}
    if reservation_nos is not None:
        query["_id"] = {"$in": list(reservation_nos)}
    return [public(r) for r in db[RESERVATIONS].find(query).sort("start", 1).limit(max(1, min(int(limit), 500)))]


def floor(db, branch_id: str, now_fn=now_pkt) -> list:
    """Every table right now: occupied (seated guests or an open dine-in order), reserved soon, free, or not in use."""
    expire_no_shows(db, now_fn, branch_id)
    now = now_fn()
    seated = {tid: r for r in db[RESERVATIONS].find({"branch_id": branch_id, "status": SEATED}) for tid in r["table_ids"]}
    upcoming: dict = {}
    for r in db[RESERVATIONS].find({"branch_id": branch_id, "status": BOOKED, "date": now.date().isoformat()}).sort("start", 1):
        for tid in r["table_ids"]:
            upcoming.setdefault(tid, r)
    from .orders import OPEN_STATUSES
    orders_by_table: dict = {}
    for o in db["orders"].find({"branch_id": branch_id, "order_type": "dine_in", "status": {"$in": list(OPEN_STATUSES)}},
                               {"order_no": 1, "table_no": 1}):
        if o.get("table_no"):
            orders_by_table.setdefault(table_id(branch_id, o["table_no"]), []).append(o["order_no"])
    soon = now + timedelta(minutes=config.RES_RESERVED_SOON_MINUTES)
    unpaid = {table_id(branch_id, no) for no in table_access.unpaid_tables(db, branch_id)}      # eaten, not paid yet
    out = []
    for t in list_tables(db, branch_id):
        tid = t["table_id"]
        nxt = upcoming.get(tid)
        if not t.get("active", True):
            state = "inactive"
        elif tid in seated or tid in orders_by_table or tid in unpaid:
            state = "occupied"
        elif nxt and _parse_iso(nxt["start"]) <= soon:
            state = "reserved"
        else:
            state = "free"
        out.append({**t, "state": state, "seated": public(seated[tid]) if tid in seated else None,
                    "next_booking": public(nxt) if nxt else None, "open_orders": orders_by_table.get(tid, []),
                    "unpaid": tid in unpaid})
    return out


def customer_view(res: dict) -> dict:
    start = _parse_iso(res["start"])
    view = {"reservation_no": res["reservation_no"], "branch": res["branch_name"], "date": f"{start:%a %d %b %Y}",
            "time": res["time"], "party_size": res["party_size"], "tables": _table_names(res["table_nos"]),
            "status": res["status"], "status_text": STATUS_TEXT[res["status"]], "name": res["guest"]["name"],
            "phone": mask_phone(res["guest"].get("phone")), "stay_minutes": res["stay_minutes"]}
    if res.get("note"):
        view["note"] = res["note"]
    if res["status"] == BOOKED:
        view["please_arrive_by"] = (start + timedelta(minutes=config.RES_GRACE_MINUTES)).strftime("%H:%M")
    return view
