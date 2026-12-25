"""
/assistant - the AI manager assistant (permission assistant.use). The rules live in app/assistant.py; see docs/ASSISTANT.md.

    GET  /assistant          how many questions you have left today, and which look-ups your role allows
    POST /assistant/ask      {"question": "How did PECHS do this week vs last week?", "branch_id": "PECHS",
                              "history": [{"question": "...", "answer": "..."}]}       (history and branch_id optional)
         -> {"answer", "sources", "lookups", "drafts", "unchecked_numbers", "questions_left", "seconds", "error"}

The API keeps no conversation: send the earlier questions and answers back in `history` (the last few are used) if a
question builds on them ("and last month?").
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from pymongo.database import Database

from .. import assistant as svc
from .. import config
from ..db import get_db
from .auth import branch_id_of, check_branch, need

router = APIRouter(prefix="/assistant", tags=["AI manager assistant"])


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(max_length=2000)
    answer: str = Field(max_length=4000)


class AskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=2000)
    branch_id: str | None = Field(None, description="The branch you are working at ('here'). Name or id.")
    history: list[Turn] = Field(default_factory=list, max_length=20)


@router.get("", summary="Questions left today and the look-ups your role allows")
def status(user: dict = Depends(need("assistant.use")), db: Database = Depends(get_db)):
    tools = svc.ManagerTools(db, user)
    return {"daily_limit": config.ASSISTANT_DAILY_LIMIT or None, "questions_left": svc.questions_left(db, user),
            "lookups": [s["name"] for s in tools.specs()], "model": config.ASSISTANT_MODEL}


@router.post("/ask", summary="Ask a question about your restaurant's data")
def ask(body: AskIn, user: dict = Depends(need("assistant.use")), db: Database = Depends(get_db)):
    home = branch_id_of(db, body.branch_id) if body.branch_id else None
    if body.branch_id and home is None:
        raise HTTPException(404, f"Unknown branch '{body.branch_id}'.")
    check_branch(user, home)
    try:
        bot = svc.build_assistant(db, user, home_branch=home)
    except Exception as exc:                                 # e.g. GEMINI_API_KEY missing
        raise HTTPException(503, f"The AI is not available: {exc}")
    bot.load_history([t.model_dump() for t in body.history])
    try:
        reply = bot.ask(body.question)
    except svc.AssistantError as exc:
        raise HTTPException(exc.status, str(exc))
    kept = svc.remember(db, user, home, body.question, reply) if not reply.error else None
    return {"id": kept, "answer": reply.text, "sources": reply.sources, "lookups": reply.lookups, "drafts": reply.drafts,
            "unchecked_numbers": reply.unchecked_numbers, "questions_left": reply.questions_left,
            "seconds": reply.seconds, "error": reply.error}
