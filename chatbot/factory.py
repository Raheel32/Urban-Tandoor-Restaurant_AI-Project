"""Builds a ready-to-use agent. The Streamlit app calls this once per browser session."""
import logging

from app.db import get_db
from app.embeddings import get_embedder
from app.indexes import ensure_order_indexes
from app import config
from .agent import ChatAgent
from .llm import GeminiLLM
from .sessions import SessionStore
from .tools import ToolBox

log = logging.getLogger(__name__)

_order_indexes_done = False


def _ensure_order_indexes(db) -> None:
    """Best effort, once per process: a user without index rights still works (the code checks duplicates itself)."""
    global _order_indexes_done
    if _order_indexes_done or not config.ORDERS_ENABLED:
        return
    try:
        ensure_order_indexes(db)
        _order_indexes_done = True
    except Exception as exc:
        log.info("Could not create the order indexes (%s); run the API or `python -m app.ingest` once.", str(exc)[:80])


def build_agent(db=None, llm=None, embedder_factory=None, summarize_overflow: bool = True) -> ChatAgent:
    db = db if db is not None else get_db()
    llm = llm or GeminiLLM()
    _ensure_order_indexes(db)
    toolbox = ToolBox(db, embedder_factory=embedder_factory or get_embedder)
    return ChatAgent(llm, toolbox, summarize_overflow=summarize_overflow)


def build_store(db=None) -> SessionStore | None:
    """The saved-chat store, or None when CHAT_PERSIST_SESSIONS=false."""
    if not config.CHAT_PERSIST_SESSIONS:
        return None
    store = SessionStore(db if db is not None else get_db())
    store.ensure_index()
    return store
