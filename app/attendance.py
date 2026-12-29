"""
ATTENDANCE: who worked when (docs/ATTENDANCE.md).

    Home > Check in / Check out        every person for themselves, with their own login (the server's clock, never the device's)
    Admin > Attendance                 a manager ("attendance.manage") corrects times, and marks late, absent or on leave

* One document per person, branch and day. A person may leave and come back: every stay is kept.
* A stay belongs to the day it STARTED: in at 18:00, out at 02:00 counts for the first day.
* Somebody who forgot to check out for more than MAX_STAY_HOURS is shown as "no check-out". Those hours count only after a
  manager typed the time. Nothing is guessed.
* Every correction is in the activity log with the old and the new times. This is a record of hours, not a payroll.

    attendance   {_id: "branch:date:username", branch_id, date, username, name, status, stays: [{in, out}], open, note, version}
"""
from datetime import date as Date, datetime, time, timedelta

from pymongo.errors import DuplicateKeyError

from chatbot.clock import now_pkt
from . import activity
from .common import clean, iso

COLLECTION = "attendance"
PRESENT, LATE, ABSENT, LEAVE = "PRESENT", "LATE", "ABSENT", "LEAVE"
STATUSES = {PRESENT: "Present", LATE: "Late", ABSENT: "Absent", LEAVE: "On leave"}
MAX_STAY_HOURS, EDIT_DAYS, MAX_STAYS = 16, 62, 6


class AttendanceError(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def _open_stay(db, username: str, now: datetime) -> dict | None:
    """The day document of a stay that is running now (at any branch)."""
    for doc in db[COLLECTION].find({"username": username, "open": True}).sort("date", -1).limit(5):
        if doc["stays"] and now - datetime.fromisoformat(doc["stays"][-1]["in"]) <= timedelta(hours=MAX_STAY_HOURS):
            return doc
    return None


def _minutes(doc: dict, now: datetime | None = None) -> int:
    total = 0
    for s in doc.get("stays") or []:
        start, end = datetime.fromisoformat(s["in"]), datetime.fromisoformat(s["out"]) if s.get("out") else now
        if end and (s.get("out") or end - start <= timedelta(hours=MAX_STAY_HOURS)):
            total += max(0, int((end - start).total_seconds() // 60))
    return total


# ---------------------------------------------------------------- everybody for themselves
def mine(db, user: dict, now: datetime) -> dict:
    doc = _open_stay(db, user["username"], now)
    today = list(db[COLLECTION].find({"username": user["username"], "date": now.date().isoformat()}))
    return {"in": bool(doc), "since": doc["stays"][-1]["in"] if doc else None, "branch_id": doc["branch_id"] if doc else None,
            "minutes": sum(_minutes(d, now) for d in ({d["_id"]: d for d in [*today, *([doc] if doc else [])]}).values())}


def check_in(db, user: dict, branch_id: str, now_fn=now_pkt) -> dict:
    now, username = now_fn(), user["username"]
    if _open_stay(db, username, now):
        raise AttendanceError("You are already checked in.")
    day, key = now.date().isoformat(), f"{branch_id}:{now.date().isoformat()}:{username}"
    try:
        db[COLLECTION].insert_one({"_id": key, "branch_id": branch_id, "date": day, "username": username, "name": user["name"],
                                   "status": PRESENT, "stays": [], "open": False, "note": None, "version": 1})
    except DuplicateKeyError:
        pass
    doc = db[COLLECTION].find_one({"_id": key})
    if len(doc["stays"]) >= MAX_STAYS:
        raise AttendanceError("That is a lot of check-ins for one day. Ask a manager to correct it.")
    r = db[COLLECTION].update_one({"_id": key, "version": doc["version"]}, {
        "$push": {"stays": {"in": iso(now), "out": None}}, "$inc": {"version": 1},
        "$set": {"open": True, "status": LATE if doc["status"] == LATE else PRESENT}})
    if r.modified_count != 1:                              # pressed twice, or on two devices together
        raise AttendanceError("You are already checked in.")
    activity.log(db, "attendance.in", by=user["name"], branch_id=branch_id, ref=username, now=now)
    return mine(db, user, now)


def check_out(db, user: dict, now_fn=now_pkt) -> dict:
    now = now_fn()
    doc = _open_stay(db, user["username"], now)
    if doc is None:
        raise AttendanceError("You are not checked in. If you forgot to check in or out, ask a manager to correct it.")
    stays = doc["stays"][:-1] + [{**doc["stays"][-1], "out": iso(now)}]
    r = db[COLLECTION].update_one({"_id": doc["_id"], "version": doc["version"]},
                                  {"$set": {"stays": stays, "open": False}, "$inc": {"version": 1}})
    if r.modified_count != 1:
        raise AttendanceError("This was just changed. Refresh and try again.")
    activity.log(db, "attendance.out", by=user["name"], branch_id=doc["branch_id"], ref=user["username"], now=now)
    return {**mine(db, user, now), "worked": _minutes({"stays": stays[-1:]})}


# ---------------------------------------------------------------- the manager
def _people(db, branch_id: str) -> list:
    return list(db["staff_users"].find({"active": True, "$or": [{"branch_ids": branch_id}, {"branch_ids": []},
                                                                {"branch_ids": {"$exists": False}}]}).sort("name", 1))


def _day(value, now: datetime) -> str:
    try:
        d = Date.fromisoformat(str(value)) if value else now.date()
    except ValueError:
        raise AttendanceError("Dates must look like 2026-12-31.", 422)
    if d > now.date():
        raise AttendanceError("This day has not come yet.", 422)
    return d.isoformat()


def _row(doc: dict | None, now: datetime) -> dict:
    doc = doc or {}
    stays = doc.get("stays") or []
    running = bool(stays and not stays[-1].get("out"))
    late_out = running and now - datetime.fromisoformat(stays[-1]["in"]) > timedelta(hours=MAX_STAY_HOURS)
    return {"status": doc.get("status"), "stays": [{"in": s["in"], "out": s.get("out")} for s in stays], "working": running and not late_out,
            "forgot": late_out or any(not s.get("out") for s in stays[:-1]), "minutes": _minutes(doc, now), "note": doc.get("note"),
            "version": doc.get("version") or 0}


def sheet(db, branch_id: str, date, now: datetime) -> dict:
    """One day: everybody of this branch, also who has nothing yet; and the month of that day per person."""
    day = _day(date, now)
    docs = {d["username"]: d for d in db[COLLECTION].find({"branch_id": branch_id, "date": day})}
    month = {}
    for d in db[COLLECTION].find({"branch_id": branch_id, "date": {"$gte": f"{day[:7]}-01", "$lte": f"{day[:7]}-31"}}):
        m = month.setdefault(d["username"], {"name": d["name"], **{s: 0 for s in STATUSES}, "minutes": 0, "forgot": 0})
        m[d["status"]] += 1
        m["minutes"] += _minutes(d, now)
        m["forgot"] += _row(d, now)["forgot"]
    rows = [{"username": u["_id"], "name": u["name"], "role": u["role"], **_row(docs.pop(u["_id"], None), now)}
            for u in _people(db, branch_id)]
    rows += [{"username": k, "name": d["name"], "role": None, **_row(d, now)} for k, d in docs.items()]     # left since then
    return {"date": day, "month": day[:7], "rows": rows,
            "months": sorted(({"username": k, **v} for k, v in month.items()), key=lambda r: r["name"])}


def _stays(day: str, rows: list, now: datetime) -> list:
    """[{"in": "18:00", "out": "02:00"}] -> full times. An "out" before its "in" is after midnight."""
    done, last = [], None
    for i, s in enumerate(rows):
        try:
            start = datetime.combine(Date.fromisoformat(day), time.fromisoformat(str(s.get("in") or "")), now.tzinfo)
            end = datetime.combine(Date.fromisoformat(day), time.fromisoformat(str(s["out"])), now.tzinfo) if s.get("out") else None
        except ValueError:
            raise AttendanceError("Type times such as 18:30.", 422)
        if end and end <= start:
            end += timedelta(days=1)
        if end is None and i < len(rows) - 1:
            raise AttendanceError("Only the last line may be without a check-out.", 422)
        if start > now or (end and end > now):
            raise AttendanceError("A time in the future cannot be saved.", 422)
        if end and end - start > timedelta(hours=MAX_STAY_HOURS):
            raise AttendanceError(f"More than {MAX_STAY_HOURS} hours between in and out: check the times.", 422)
        if last and start < last:
            raise AttendanceError("The times overlap. Put them in order.", 422)
        last = end
        done.append({"in": iso(start), "out": iso(end) if end else None})
    return done


def _brief(doc: dict | None) -> str:
    if not doc:
        return "nothing"
    times = ", ".join(f"{s['in'][11:16]}-{(s.get('out') or '')[11:16] or '?'}" for s in doc["stays"])
    return STATUSES[doc["status"]] + (f" {times}" if times else "")


def correct(db, *, branch_id: str, username: str, date, status: str, stays: list | None = None, note=None, version: int = 0,
            by: str, now_fn=now_pkt) -> dict:
    """A manager sets a person's day. The log keeps what it was before."""
    now = now_fn()
    day = _day(date, now)
    if (now.date() - Date.fromisoformat(day)).days > EDIT_DAYS:
        raise AttendanceError(f"Days older than {EDIT_DAYS} days cannot be changed any more.")
    if status not in STATUSES:
        raise AttendanceError(f"Choose one of: {', '.join(STATUSES.values())}.", 422)
    key = f"{branch_id}:{day}:{username}"
    old = db[COLLECTION].find_one({"_id": key})
    person = next((u for u in _people(db, branch_id) if u["_id"] == username), None)
    if person is None and old is None:
        raise AttendanceError("This person does not work at this branch.", 404)
    rows = [s for s in (stays or []) if s.get("in") or s.get("out")][:MAX_STAYS]
    if status in (ABSENT, LEAVE) and rows:
        raise AttendanceError(f"{STATUSES[status]}: remove the times first.", 422)
    if (old or {}).get("version", 0) != int(version or 0):
        raise AttendanceError("This day was just changed (maybe they checked in or out). Look at it again.")
    times = _stays(day, rows, now)
    # the form knows hours and minutes only: a time that was not changed keeps its seconds
    known = {t[:16]: t for s in (old or {}).get("stays", []) for t in (s["in"], s.get("out")) if t}
    times = [{k: known.get(v[:16], v) if v else None for k, v in s.items()} for s in times]
    new = {"branch_id": branch_id, "date": day, "username": username, "name": (person or old)["name"], "status": status,
           "stays": times, "open": bool(times and not times[-1]["out"]), "note": clean(note, 120) or None}
    if new["open"]:
        running = _open_stay(db, username, now)
        if running and running["_id"] != key:
            raise AttendanceError("This person is checked in on another day or at the other branch. Correct that first.")
    try:
        if old:
            r = db[COLLECTION].update_one({"_id": key, "version": old["version"]}, {"$set": new, "$inc": {"version": 1}})
            if r.modified_count != 1:
                raise AttendanceError("This day was just changed. Look at it again.")
        else:
            db[COLLECTION].insert_one({"_id": key, **new, "version": 1})
    except DuplicateKeyError:
        raise AttendanceError("This day was just changed. Look at it again.")
    activity.log(db, "attendance.corrected", by=by, branch_id=branch_id, ref=username, now=now,
                 detail=f"{new['name']}, {day}: {_brief(old)} -> {_brief(new)}" + (f" ({new['note']})" if new["note"] else ""))
    return db[COLLECTION].find_one({"_id": key})
