"""Builds a ready-to-use agent. The Streamlit app calls this once per browser session."""
from app.db import get_db
from app.embeddings import get_embedder
from .agent import ChatAgent
from .llm import GeminiLLM
from .tools import ToolBox


def build_agent(db=None, llm=None, embedder_factory=None) -> ChatAgent:
    db = db if db is not None else get_db()
    llm = llm or GeminiLLM()
    toolbox = ToolBox(db, embedder_factory=embedder_factory or get_embedder)
    return ChatAgent(llm, toolbox)
