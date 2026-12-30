"""
WEEKLY STAFF SCHEDULE: who works on which day (docs/SCHEDULE.md).

    Admin > Schedule     "schedule.manage" (only admins at first) changes it; managers can look
    Home                 everybody sees their own next days

* Ready shifts (Morning, Evening ...) are made once per branch; a tap fills their times in. Free times work too.
* Times are copied into the plan: changing a ready shift later does not change weeks that are already planned.
* An end before the start is after midnight. One person can never be planned at two places at the same time.
* It is a plan. The hours that are paid come from Attendance (check-in and check-out), never from here.

    schedule_shifts   {_id: branch_id, shifts: [{name, start, end}]}
    schedule          {_id: "branch:date:username", branch_id, date, username, name, off, slots: [{name, start, end}], note}
"""
from datetime import date as Date, datetime, time, timedelta

from chatbot.clock import now_pkt
from . import activity, attendance
from .common import clean, iso

PLAN, SHIFTS = "schedule", "schedule_shifts"
MAX_SHIFTS, MAX_SLOTS, MAX_HOURS, AHEAD_DAYS, BACK_DAYS = 8, 2, 16, 90, 7


class ScheduleError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _date(value) -> Date:
    try:
        return Date.fromisoformat(str(value))
    except ValueError:
        raise ScheduleError("Dates must look like 2026-12-31.")


def _slot(s: dict) -> dict:
    try:
        start, end = (time.fromisoformat(str(s.get(k) or "")).strftime("%H:%M") for k in ("start", "end"))
    except (ValueError, AttributeError):
        raise ScheduleError("Type both times, such as 16:00 and 00:00.")
    if start == end:
        raise ScheduleError("Start and end cannot be the same time.")
    slot = {"name": clean(s.get("name"), 24) or None, "start": start, "end": end}
    if minutes([slot]) > MAX_HOURS * 60:
        raise ScheduleError(f"{start} to {end} is more than {MAX_HOURS} hours. Check the times.")
    return slot


def _span(day: Date, slot: dict) -> tuple:
    start = datetime.combine(day, time.fromisoformat(slot["start"]))
    end = datetime.combine(day, time.fromisoformat(slot["end"]))
    return start, end if end > start else end + timedelta(days=1)


def minutes(slots: list) -> int:
    day = Date(2000, 1, 1)
    return sum(int((e - s).total_seconds() // 60) for s, e in (_span(day, x) for x in slots or []))


def save_shifts(db, branch_id: str, rows, *, by: str, now_fn=now_pkt) -> list:
    found = []
    for r in rows or []:
        slot = _slot(r)
        if len(slot["name"] or "") < 2:
            raise ScheduleError("Give every shift a name, for example Morning.")
        if slot["name"].lower() in {f["name"].lower() for f in found}:
            raise ScheduleError(f"There are two shifts called {slot['name']}.")
        found.append(slot)
    if len(found) > MAX_SHIFTS:
        raise ScheduleError(f"At most {MAX_SHIFTS} shifts.")
    db[SHIFTS].update_one({"_id": branch_id}, {"$set": {"shifts": found}}, upsert=True)
    activity.log(db, "schedule.shifts", by=by, branch_id=branch_id, now=now_fn(), detail=", ".join(f"{f['name']} {f['start']}-{f['end']}" for f in found) or "none")
    return found


def _free(db, username: str, key: str, day: Date, slots: list) -> None:
    """Refuse two shifts at the same time, also with the other branch and with a night shift of the day before."""
    mine = sorted((_span(day, s) for s in slots))
    for a, b in zip(mine, mine[1:]):
        if b[0] < a[1]:
            raise ScheduleError("The two times overlap.")
    near = [(day + timedelta(days=n)).isoformat() for n in (-1, 0, 1)]
    for other in db[PLAN].find({"username": username, "date": {"$in": near}, "_id": {"$ne": key}}):
        for s in other.get("slots") or []:
            a, b = _span(Date.fromisoformat(other["date"]), s)
            if any(x < b and a < y for x, y in mine):
                where = "" if other["_id"].split(":")[0] == key.split(":")[0] else f" at {(db['branches'].find_one({'_id': other['branch_id']}) or {}).get('branch_name') or 'the other branch'}"
                raise ScheduleError(f"{other['name']} already works {other['date']} {s['start']} to {s['end']}{where}.", 409)


def save(db, *, branch_id: str, username, date, slots=None, off=False, note=None, by: str, now_fn=now_pkt, quiet: bool = False) -> dict | None:
    """One person on one day. No times and not off = empty again."""
    now, day = now_fn(), _date(date)
    if not now.date() - timedelta(days=BACK_DAYS) <= day <= now.date() + timedelta(days=AHEAD_DAYS):
        raise ScheduleError(f"Plan from {BACK_DAYS} days ago up to {AHEAD_DAYS} days ahead.")
    person = next((u for u in attendance._people(db, branch_id) if u["_id"] == username), None)
    if person is None:
        raise ScheduleError("This person does not work at this branch.", 404)
    times = [] if off else sorted((_slot(s) for s in slots or []), key=lambda s: s["start"])
    if len(times) > MAX_SLOTS:
        raise ScheduleError(f"At most {MAX_SLOTS} shifts on one day.")
    key = f"{branch_id}:{day.isoformat()}:{username}"
    _free(db, username, key, day, times)
    doc = {"branch_id": branch_id, "date": day.isoformat(), "username": username, "name": person["name"], "off": bool(off), "slots": times,
           "note": clean(note, 80) or None, "by": by, "at": iso(now)}
    if times or off or doc["note"]:
        db[PLAN].replace_one({"_id": key}, doc, upsert=True)
    else:
        db[PLAN].delete_one({"_id": key})
        doc = None
    if not quiet:
        said = "day off" if off else ", ".join(f"{s['start']}-{s['end']}" for s in times) or "empty"
        activity.log(db, "schedule.changed", by=by, branch_id=branch_id, ref=username, now=now, detail=f"{person['name']}, {day.isoformat()}: {said}")
    return doc


def copy_week(db, branch_id: str, start, *, by: str, now_fn=now_pkt) -> dict:
    """Fill the empty days of this week with the week before. Nothing that is already planned is changed."""
    monday, now = _monday(_date(start)), now_fn()
    done = skipped = 0
    before = db[PLAN].find({"branch_id": branch_id, "date": {"$gte": (monday - timedelta(days=7)).isoformat(), "$lt": monday.isoformat()}})
    for old in sorted(before, key=lambda d: d["_id"]):
        day = Date.fromisoformat(old["date"]) + timedelta(days=7)
        if day < now.date() or db[PLAN].find_one({"_id": f"{branch_id}:{day.isoformat()}:{old['username']}"}, {"_id": 1}):
            continue
        try:
            save(db, branch_id=branch_id, username=old["username"], date=day, slots=old.get("slots"), off=old.get("off"), by=by, now_fn=now_fn, quiet=True)
            done += 1
        except ScheduleError:                                         # left the restaurant, or works at the other branch then
            skipped += 1
    if done:
        activity.log(db, "schedule.copied", by=by, branch_id=branch_id, now=now, detail=f"Week of {monday.isoformat()}: {done} days copied")
    return {"copied": done, "skipped": skipped}


def _monday(day: Date) -> Date:
    return day - timedelta(days=day.weekday())


def week(db, branch_id: str, start, now) -> dict:
    monday = _monday(_date(start) if start else now.date())
    dates = [(monday + timedelta(days=n)).isoformat() for n in range(7)]
    plan: dict = {}
    for d in db[PLAN].find({"branch_id": branch_id, "date": {"$in": dates}}):
        plan.setdefault(d["username"], {})[d["date"]] = d
    came = {(d["username"], d["date"]): d for d in db[attendance.COLLECTION].find({"branch_id": branch_id, "date": {"$in": dates}})}

    def cell(username, date):
        d, a = plan.get(username, {}).get(date), came.get((username, date))
        if not d and not a:
            return None
        return {"off": bool((d or {}).get("off")), "slots": (d or {}).get("slots") or [], "note": (d or {}).get("note"),
                "came": a["stays"][0]["in"] if a and a.get("stays") else None, "status": (a or {}).get("status"),
                "missing": bool(d and d["slots"] and not a and date < now.date().isoformat())}
    people = [(u["_id"], u["name"], u["role"]) for u in attendance._people(db, branch_id)]
    people += [(k, next(iter(v.values()))["name"], None) for k, v in plan.items() if k not in {p[0] for p in people}]      # left since then
    rows = [{"username": k, "name": name, "role": role, "days": {x: cell(k, x) for x in dates},
             "minutes": sum(minutes(d.get("slots")) for d in plan.get(k, {}).values())} for k, name, role in people]
    return {"monday": dates[0], "dates": dates, "rows": rows, "shifts": (db[SHIFTS].find_one({"_id": branch_id}) or {}).get("shifts") or [],
            "working": {x: sum(bool((r["days"][x] or {}).get("slots")) for r in rows) for x in dates},
            "first": (now.date() - timedelta(days=BACK_DAYS)).isoformat(), "last": (now.date() + timedelta(days=AHEAD_DAYS)).isoformat()}


def mine(db, username: str, now, days: int = 7) -> list:
    """A person's own next days, at every branch."""
    dates = [(now.date() + timedelta(days=n)).isoformat() for n in range(days)]
    names = {b["_id"]: b.get("branch_name") for b in db["branches"].find({}, {"branch_name": 1})}
    return [{"date": d["date"], "off": bool(d.get("off")), "slots": d.get("slots") or [], "note": d.get("note"), "branch": names.get(d["branch_id"])}
            for d in db[PLAN].find({"username": username, "date": {"$in": dates}}).sort("date", 1)]
