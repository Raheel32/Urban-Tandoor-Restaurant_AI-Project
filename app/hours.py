"""
OPENING HOURS - when each branch takes orders and bookings, and the manager's "close now" switch. One place for the rule,
used by the chat, the customer app, orders, bookings and the staff page.

    branch_hours (one document per branch)
        always_open   true = 24/7 (the default: the data says both branches are open 24/7)
        week          {"mon": {"open": "12:00", "close": "02:00", "closed": false}, ...}   close <= open = after midnight
        closed_dates  [{"date": "2027-03-31", "reason": "Eid"}]                            the whole day (and its night)
        closed_now    {"until": "2026-12-15T22:00:00+05:00", "reason": "gas issue", "by": "Asif"}   or null

* Customers (the chat and the app) can only order while the branch is open, and not in the last ORDER_LAST_CALL_MINUTES
  before closing. A pickup "later today" must be at a time the branch is open. Staff can still enter orders: the walk-in
  at the counter is not stopped by the website being closed.
* A chat booking must start while the branch is open and the table must be free again by closing time.
* "Close now" stops customer orders at once, for a set time, with a reason ("rush", "gas issue"). It reopens by itself.
* Everything is in Karachi time (chatbot/clock.py).

See docs/HOURS.md.
"""
import logging
import re
from datetime import datetime, timedelta

from chatbot.clock import now_pkt
from . import activity
from . import config
from .common import clean, find_branch, iso

log = logging.getLogger(__name__)

HOURS = "branch_hours"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_NAMES = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday", "fri": "Friday",
             "sat": "Saturday", "sun": "Sunday"}
TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


class HoursError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


# ------------------------------------------------------------------ small helpers
def clock_text(dt: datetime) -> str:
    """'12:00 PM', '2:30 AM' - how customers read a time."""
    return dt.strftime("%I:%M %p").lstrip("0")


def when_text(dt: datetime, now: datetime) -> str:
    """'12:00 PM', 'tomorrow 12:00 PM', 'Monday 12:00 PM'."""
    days = (dt.date() - now.date()).days
    if days <= 0:
        return clock_text(dt)
    if days == 1:
        return f"tomorrow {clock_text(dt)}"
    return f"{dt:%A} {clock_text(dt)}"


def _hhmm(text, name: str) -> str:
    m = TIME_RE.match(str(text or "").strip())
    if not m:
        raise HoursError(f"{name} must be a time like 12:00 or 23:30 (24-hour clock).")
    return f"{int(m[1]):02d}:{m[2]}"


def _at(day: datetime, hhmm: str) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return day.replace(hour=h, minute=m, second=0, microsecond=0)


def _parse(text) -> datetime | None:
    try:
        return datetime.fromisoformat(text) if text else None
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ reading
def default_hours(branch_id: str) -> dict:
    return {"branch_id": branch_id, "always_open": True,
            "week": {d: {"open": "12:00", "close": "02:00", "closed": False} for d in DAYS},
            "closed_dates": [], "closed_now": None}


def get_hours(db, branch_id: str) -> dict:
    doc = db[HOURS].find_one({"_id": branch_id})
    base = default_hours(branch_id)
    if doc:
        base.update({k: v for k, v in doc.items() if k != "_id"})
    return base


def _closed_dates(h: dict) -> dict:
    return {c["date"]: c.get("reason") for c in h.get("closed_dates") or []}


def shifts(h: dict, around: datetime, days_ahead: int = 8) -> list:
    """The opening periods (start, end) from the day before `around` up to `days_ahead` days after it, in time order.
    A closed date removes the period that STARTS on that date. 24/7 = one period per day, midnight to midnight."""
    out = []
    closed = _closed_dates(h)
    first = around.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
    for k in range(days_ahead + 2):
        day = first + timedelta(days=k)
        if day.date().isoformat() in closed:
            continue
        if h.get("always_open", True):
            out.append((day, day + timedelta(days=1)))
            continue
        d = (h.get("week") or {}).get(DAYS[day.weekday()]) or {}
        if d.get("closed") or not d.get("open") or not d.get("close"):
            continue
        start, end = _at(day, d["open"]), _at(day, d["close"])
        if end <= start:
            end += timedelta(days=1)                    # closes after midnight
        out.append((start, end))
    merged: list = []                                    # 24/7 days (and back-to-back shifts) join into one period
    for s, e in out:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def status(db, branch_id: str, at: datetime | None = None, now_fn=now_pkt) -> dict:
    """Is the branch open at `at` (default: now)? With the times customers need:
    {"open", "accepting", "text", "reason", "opens_at", "closes_at", "last_order_at", "always_open"}"""
    now = now_fn()
    at = at or now
    h = get_hours(db, branch_id)
    manual = h.get("closed_now") or None
    until = _parse((manual or {}).get("until"))
    periods = shifts(h, at)
    current = next(((s, e) for s, e in periods if s <= at < e), None)
    nxt = next((s for s, e in periods if s > at), None)
    out = {"always_open": bool(h.get("always_open", True)) and not h.get("closed_dates"), "reason": None,
           "opens_at": None, "closes_at": None, "last_order_at": None}
    if until and at < until:                             # the manager closed the branch for now
        later = next((max(s, until) for s, e in periods if e > until), None)
        out.update(open=False, accepting=False, reason=manual.get("reason") or "closed for now",
                   opens_at=iso(later) if later else None)
        out["text"] = f"Closed for now ({out['reason']})" + (f", opens {when_text(later, at)}" if later else "")
        return out
    if current is None:
        reason = _closed_dates(h).get(at.date().isoformat())
        out.update(open=False, accepting=False, reason=reason, opens_at=iso(nxt) if nxt else None)
        out["text"] = "Closed" + (f" ({reason})" if reason else "") + (f", opens {when_text(nxt, at)}" if nxt else "")
        return out
    start, end = current
    endless = end - at > timedelta(days=7)               # 24/7 with no closing in sight
    last = None if endless else end - timedelta(minutes=config.ORDER_LAST_CALL_MINUTES)
    out.update(open=True, accepting=last is None or at < last, closes_at=None if endless else iso(end),
               last_order_at=iso(last) if last else None)
    if endless:
        out["text"] = "Open 24 hours"
    elif out["accepting"]:
        out["text"] = f"Open, closes {when_text(end, at)}"
    else:
        out["text"] = f"Closing soon: last orders were until {clock_text(last)}"
        out["reason"] = "last orders taken"
    return out


def check_customer_order(db, branch_id: str, branch_name: str, at: datetime | None = None, now_fn=now_pkt) -> None:
    """Raises HoursError (with the other branches that ARE open) when customers cannot order from this branch now."""
    s = status(db, branch_id, at, now_fn)
    if s["accepting"]:
        return
    when = f" It opens {when_text(_parse(s['opens_at']), at or now_fn())}." if s.get("opens_at") else ""
    why = f" ({s['reason']})" if s.get("reason") and s["reason"] != "last orders taken" else ""
    if s["open"]:
        msg = f"{branch_name} is about to close and is not taking more orders today.{when}"
    else:
        msg = f"{branch_name} is closed right now{why}.{when}"
    others = [b["branch_name"] for b in db["branches"].find({"_id": {"$ne": branch_id}}, {"branch_name": 1})
              if status(db, b["_id"], at, now_fn)["accepting"]]
    if others:
        msg += f" {', '.join(others)} is open: you can order from there."
    raise HoursError(msg, 409)


def check_booking(db, branch_id: str, branch_name: str, start: datetime, end: datetime, now_fn=now_pkt) -> None:
    """A booking must start while the branch is open (the manager's 'close now' counts only while it lasts) and the table
    must be free again by closing time."""
    h = get_hours(db, branch_id)
    until = _parse((h.get("closed_now") or {}).get("until"))
    if until and start < until:
        raise HoursError(f"{branch_name} is closed until {when_text(until, now_fn())} "
                         f"({(h.get('closed_now') or {}).get('reason') or 'closed for now'}). Please choose a later time.",
                         409)
    period = next(((s, e) for s, e in shifts(h, start) if s <= start < e), None)
    if period is None:
        reason = _closed_dates(h).get(start.date().isoformat())
        raise HoursError(f"{branch_name} is closed then{f' ({reason})' if reason else ''}. {hours_text(h)}", 409)
    if end > period[1]:
        raise HoursError(f"{branch_name} closes at {clock_text(period[1])}: the table would not be free in time. Please "
                         "choose an earlier time.", 409)


def hours_text(h: dict) -> str:
    """'Open 24 hours, every day.' / 'Mon-Thu 12:00 PM to 2:00 AM; Fri closed; ...'"""
    if h.get("always_open", True):
        text = "Open 24 hours, every day."
    else:
        parts = []
        for d in DAYS:
            x = (h.get("week") or {}).get(d) or {}
            day = DAY_NAMES[d][:3]
            parts.append(f"{day} closed" if x.get("closed") else
                         f"{day} {clock_text(_at(datetime(2026, 1, 1), x['open']))} to "
                         f"{clock_text(_at(datetime(2026, 1, 1), x['close']))}")
        text = "; ".join(parts) + "."
    dates = [f"{c['date']}" + (f" ({c['reason']})" if c.get("reason") else "") for c in h.get("closed_dates") or []]
    if dates:
        text += f" Closed on {', '.join(dates[:5])}."
    return text


def public(db, branch: dict, now_fn=now_pkt) -> dict:
    """What customers see about a branch's hours."""
    h = get_hours(db, branch["_id"])
    s = status(db, branch["_id"], now_fn=now_fn)
    return {"open": s["open"], "accepting": s["accepting"], "status_text": s["text"], "hours_text": hours_text(h),
            "opens_at": s["opens_at"], "closes_at": s["closes_at"], "last_order_at": s["last_order_at"]}


# ------------------------------------------------------------------ changing (staff)
def _branch(db, branch) -> dict:
    b = find_branch(db, branch)
    if b is None:
        raise HoursError(f"Unknown branch '{branch}'.", 404)
    return b


def _save(db, branch_id: str, changes: dict, by: str, now_fn) -> dict:
    db[HOURS].update_one({"_id": branch_id}, {"$set": {**changes, "branch_id": branch_id, "updated_at": iso(now_fn()),
                                                       "updated_by": clean(by, 60) or "staff"}}, upsert=True)
    return get_hours(db, branch_id)


def set_week(db, branch, *, always_open: bool, week: dict | None = None, by: str = "staff", now_fn=now_pkt) -> dict:
    """always_open=True: 24/7. Otherwise `week` = {"mon": {"open": "12:00", "close": "02:00", "closed": False}, ...}."""
    b = _branch(db, branch)
    clean_week = get_hours(db, b["_id"])["week"]
    if not always_open:
        if not week:
            raise HoursError("Give the opening times for each day, or choose 24/7.")
        for d in DAYS:
            x = week.get(d) or {}
            if x.get("closed"):
                clean_week[d] = {**clean_week[d], "closed": True}
                continue
            start, end = _hhmm(x.get("open"), f"{DAY_NAMES[d]} opening"), _hhmm(x.get("close"), f"{DAY_NAMES[d]} closing")
            if start == end:
                raise HoursError(f"{DAY_NAMES[d]}: opening and closing are the same time. For 24 hours choose 24/7.")
            clean_week[d] = {"open": start, "close": end, "closed": False}
        if all(clean_week[d]["closed"] for d in DAYS):
            raise HoursError("Every day is closed. To stop orders for a while, use 'Close now' instead.")
    h = _save(db, b["_id"], {"always_open": bool(always_open), "week": clean_week}, by, now_fn)
    activity.log(db, "hours.changed", by=clean(by, 60) or "staff", branch_id=b["_id"], ref=b["_id"], now=now_fn(),
                 detail=hours_text({**h, "closed_dates": []}))
    return h


def add_closed_date(db, branch, date: str, reason=None, *, by: str = "staff", now_fn=now_pkt) -> dict:
    b = _branch(db, branch)
    try:
        day = datetime.fromisoformat(str(date)).date()
    except ValueError:
        raise HoursError("The date must look like 2027-03-31.")
    if day < now_fn().date():
        raise HoursError("That date is in the past.")
    h = get_hours(db, b["_id"])
    dates = [c for c in h.get("closed_dates") or [] if c["date"] != day.isoformat()]
    dates.append({"date": day.isoformat(), "reason": clean(reason, 60) or None})
    dates.sort(key=lambda c: c["date"])
    h = _save(db, b["_id"], {"closed_dates": dates[-60:]}, by, now_fn)
    activity.log(db, "hours.closed_date", by=clean(by, 60) or "staff", branch_id=b["_id"], ref=day.isoformat(),
                 now=now_fn(), detail=f"Closed on {day:%a %d %b %Y}" + (f" ({clean(reason, 60)})" if reason else ""))
    return h


def remove_closed_date(db, branch, date: str, *, by: str = "staff", now_fn=now_pkt) -> dict:
    b = _branch(db, branch)
    h = get_hours(db, b["_id"])
    kept = [c for c in h.get("closed_dates") or [] if c["date"] != str(date)]
    if len(kept) == len(h.get("closed_dates") or []):
        raise HoursError(f"{date} is not a closed date.", 404)
    h = _save(db, b["_id"], {"closed_dates": kept}, by, now_fn)
    activity.log(db, "hours.open_date", by=clean(by, 60) or "staff", branch_id=b["_id"], ref=str(date), now=now_fn(),
                 detail=f"{date} is a normal day again")
    return h


def close_now(db, branch, *, minutes: int, reason, by: str = "staff", now_fn=now_pkt) -> dict:
    """Stop customer orders at once, for `minutes` (15 minutes to 24 hours). It reopens by itself."""
    b = _branch(db, branch)
    why = clean(reason, 80)
    if len(why) < 3:
        raise HoursError("Give a short reason (customers see it), e.g. 'kitchen very busy'.")
    try:
        mins = int(minutes)
    except (TypeError, ValueError):
        raise HoursError("Choose for how long.")
    if not 15 <= mins <= 24 * 60:
        raise HoursError("Close for 15 minutes up to 24 hours.")
    now = now_fn()
    until = now + timedelta(minutes=mins)
    h = _save(db, b["_id"], {"closed_now": {"until": iso(until), "reason": why, "by": clean(by, 60) or "staff",
                                            "at": iso(now)}}, by, now_fn)
    activity.log(db, "hours.closed_now", by=clean(by, 60) or "staff", branch_id=b["_id"], ref=b["_id"], now=now,
                 detail=f"Closed until {until:%H:%M}: {why}")
    return h


def reopen(db, branch, *, by: str = "staff", now_fn=now_pkt) -> dict:
    b = _branch(db, branch)
    h = _save(db, b["_id"], {"closed_now": None}, by, now_fn)
    activity.log(db, "hours.reopened", by=clean(by, 60) or "staff", branch_id=b["_id"], ref=b["_id"], now=now_fn(),
                 detail="Open again (close-now switched off)")
    return h
