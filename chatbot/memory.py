"""
Glue between the agent and the session store: start a new session or resume a saved one, and save after each change.
Kept free of Streamlit so it can be tested on its own.
"""
import logging
from dataclasses import dataclass, field

from .sessions import clean_session_id, new_session_id

log = logging.getLogger(__name__)


@dataclass
class SessionStart:
    sid: str
    resumed: bool = False
    notices: list = field(default_factory=list)       # e.g. cart items that could not be restored
    message_count: int = 0
    reason: str | None = None                         # why a requested session was NOT resumed: invalid | not_found | unavailable


def start_or_resume(store, agent, requested) -> SessionStart:
    """`requested` is whatever the visitor supplied (URL parameter or pasted text). Never raises."""
    sid = clean_session_id(requested)
    reason = None
    if requested and sid is None:
        reason = "invalid"
    elif sid is not None and store is not None:
        try:
            found = store.load(sid)
        except Exception as exc:
            log.warning("Could not load session: %s", str(exc)[:100])
            found, reason = None, "unavailable"
        if found is not None:
            return SessionStart(sid, True, agent.import_state(found["state"]), found["message_count"])
        reason = reason or "not_found"
    elif sid is not None:
        reason = "unavailable"                         # saving is switched off, so there is nothing to resume
    return SessionStart(new_session_id(), False, [], 0, reason)


def persist(store, sid: str, agent, message_count: int) -> str | None:
    """Save the chat. Returns None on success, or a short customer-safe message if saving is not possible."""
    if store is None:
        return "Saved chats are switched off, so this chat will be lost if you refresh."
    try:
        store.save(sid, agent.export_state(), message_count)
        return None
    except Exception as exc:
        log.warning("Could not save session: %s", str(exc)[:150])
        return "This chat can't be saved right now, so it will be lost if you refresh."
