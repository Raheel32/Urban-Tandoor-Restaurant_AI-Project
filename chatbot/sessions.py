"""
Saved chat sessions.

A session ID is a random 128-bit token (22 URL-safe characters). It is the ONLY key to a saved chat, like a bearer
token: anyone who has the link or the ID can open that chat and cart. That is why it is long and random (nobody can guess
one), and why a saved chat expires 24 hours after its last message.

What is stored (collection `chat_sessions`, one document per session):
    _id           the session ID
    state         {transcript: [...text only...], summary: "...", cart: {...}}   (see ChatAgent.export_state)
    message_count how many customer messages were sent (so refreshing cannot reset the per-session message cap)
    created_at / updated_at / expires_at    (expires_at drives both the TTL index and the check in load())
"""
import logging
import re
import secrets
from datetime import datetime, timedelta, timezone

from app import config
from app.indexes import ensure_session_index

log = logging.getLogger(__name__)

SESSION_ID_RE = re.compile(r"[A-Za-z0-9_-]{16,64}")


def new_session_id() -> str:
    return secrets.token_urlsafe(16)


def clean_session_id(value) -> str | None:
    """Returns the ID if it has the right shape, else None. Rejects non-strings, lists and anything with odd characters,
    so a crafted URL can never reach the database as a query."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value if SESSION_ID_RE.fullmatch(value) else None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)          # naive UTC, which is how PyMongo returns dates


class SessionStore:
    COLLECTION = "chat_sessions"

    def __init__(self, db, ttl_hours: float | None = None, now_fn=_utcnow):
        self.coll = db[self.COLLECTION]
        self.db = db
        self.ttl = timedelta(hours=config.CHAT_SESSION_TTL_HOURS if ttl_hours is None else ttl_hours)
        self.now_fn = now_fn

    def ensure_index(self) -> None:
        """Best effort: the app user may not be allowed to create indexes. The ingest job creates it too."""
        try:
            ensure_session_index(self.db)
        except Exception as exc:
            log.info("Could not create the chat_sessions TTL index (%s); expiry is still enforced in load()", str(exc)[:80])

    def load(self, session_id: str) -> dict | None:
        sid = clean_session_id(session_id)
        if sid is None:
            return None
        doc = self.coll.find_one({"_id": sid})
        if doc is None:
            return None
        expires = doc.get("expires_at")
        if expires is not None and expires <= self.now_fn():             # the TTL monitor can lag by up to a minute
            return None
        return {"state": doc.get("state") or {}, "message_count": int(doc.get("message_count") or 0),
                "updated_at": doc.get("updated_at")}

    def save(self, session_id: str, state: dict, message_count: int = 0) -> None:
        sid = clean_session_id(session_id)
        if sid is None:
            raise ValueError("invalid session id")
        now = self.now_fn()
        self.coll.update_one({"_id": sid}, {
            "$set": {"state": state, "message_count": int(message_count), "updated_at": now,
                     "expires_at": now + self.ttl},                       # sliding: every message extends the 24 hours
            "$setOnInsert": {"created_at": now}}, upsert=True)

    def delete(self, session_id: str) -> bool:
        sid = clean_session_id(session_id)
        return bool(sid) and self.coll.delete_one({"_id": sid}).deleted_count > 0
