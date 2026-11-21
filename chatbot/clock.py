"""Time helpers. Pakistan has no daylight saving time, so a fixed UTC+5 offset is correct and needs no tz database."""
import re
from datetime import datetime, timedelta, timezone

PKT = timezone(timedelta(hours=5))


def now_pkt() -> datetime:
    return datetime.now(PKT)


_WINDOW = re.compile(r"(\d{1,2}):(\d{2})\s*[–—-]\s*(\d{1,2}):(\d{2})")


def in_service_window(window: str | None, now: datetime) -> bool | None:
    """True/False if `window` is a time range like '06:00–12:00 (demo)'; None if unrestricted ('All day')."""
    if not window:
        return None
    m = _WINDOW.search(window)
    if not m:
        return None
    start = int(m[1]) * 60 + int(m[2])
    end = int(m[3]) * 60 + int(m[4])
    current = now.hour * 60 + now.minute
    return start <= current < end if start <= end else (current >= start or current < end)   # overnight windows
