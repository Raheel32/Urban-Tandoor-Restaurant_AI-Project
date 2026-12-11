"""
Small helpers shared by the services (orders, reservations, bills, days, staff, activity).
They used to be copied into each file; keeping one copy means one place to read and fix.
"""
from datetime import datetime


def iso(dt: datetime) -> str:
    """A time as text, to the second, with its time zone: '2026-12-10T20:15:03+05:00'. Text sorts correctly by time."""
    return dt.isoformat(timespec="seconds")


def clean(text, limit: int = 60) -> str:
    """Tidy free text from a person: no line breaks or double spaces, at most `limit` characters. None -> ''."""
    return " ".join(str(text if text is not None else "").split())[:limit]


def find_branch(db, text) -> dict | None:
    """'PECHS', 'pechs', 'UTG-KHI-001' or a unique part of the name ('gulsh') -> that branch's document, else None."""
    wanted = clean(text, 80).lower()
    if not wanted:
        return None
    branches = list(db["branches"].find())
    exact = [b for b in branches if wanted in (b["_id"].lower(), b["branch_name"].lower())]
    found = exact or [b for b in branches if wanted in b["branch_name"].lower()]
    return found[0] if len(found) == 1 else None


def branch_names(db) -> str:
    """'PECHS, Gulshan-e-Iqbal' for messages such as 'We have: ...'."""
    return ", ".join(b["branch_name"] for b in db["branches"].find({}, {"branch_name": 1}).sort("_id"))
