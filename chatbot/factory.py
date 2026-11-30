"""Builds a ready-to-use agent. The Streamlit app calls this once per browser session."""
from app.db import get_db
from app.embeddings import get_embedder
from app import config
from .agent import ChatAgent
from .llm import GeminiLLM
from .sessions import SessionStore
from .tools import ToolBox


def build_agent(db=None, llm=None, embedder_factory=None, summarize_overflow: bool = True) -> ChatAgent:
    db = db if db is not None else get_db()
    llm = llm or GeminiLLM()
    toolbox = ToolBox(db, embedder_factory=embedder_factory or get_embedder)
    return ChatAgent(llm, toolbox, summarize_overflow=summarize_overflow)


def build_store(db=None) -> SessionStore | None:
    """The saved-chat store, or None when CHAT_PERSIST_SESSIONS=false."""
    if not config.CHAT_PERSIST_SESSIONS:
        return None
    store = SessionStore(db if db is not None else get_db())
    store.ensure_index()
    return store
