"""
SUGGESTION BOX (docs/HUB.md): a guest writes what they liked or what could be better, without an order and without a name.

    #/suggest ──► suggestions ──► staff dashboard > Customers > Suggestions ──► "Done"

* Anonymous unless the guest types a phone number because they want an answer. Nothing else is kept that says who wrote it: no
  account, no chat, no internet address (only the hashed daily counter of app/abuse.py, which is not linked to the text).
* It is not a complaint. A problem with an ORDER belongs to that order (app/complaints.py), where staff can give a credit.

    suggestions   {_id, text, phone | None, branch_id | None, status: new | done, created_at, done_at, done_by}
"""
import secrets

from chatbot.clock import now_pkt
from . import activity
from .common import clean, iso
from .orders import normalize_phone

SUGGESTIONS = "suggestions"
NEW, DONE = "new", "done"
MIN, MAX = 5, 600


class SuggestionError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def add(db, *, text, phone=None, branch_id: str | None = None, now_fn=now_pkt) -> dict:
    words = clean(text, MAX)
    if len(words) < MIN:
        raise SuggestionError("Please write a few words.")
    number = None
    if clean(phone):
        number = normalize_phone(phone)
        if number is None:
            raise SuggestionError("Please enter a Pakistani mobile number such as 0300 1234567, or leave it empty.")
    now = now_fn()
    doc = {"_id": secrets.token_hex(8), "text": words, "phone": number, "branch_id": branch_id, "status": NEW, "created_at": iso(now)}
    db[SUGGESTIONS].insert_one(doc)
    return doc


def _for(branch_id: str) -> dict:
    """This branch's own, and the ones that were not written at a counter (no branch): every branch sees those."""
    return {"branch_id": {"$in": [branch_id, None]}}


def rows(db, branch_id: str, *, show: str = NEW, limit: int = 200) -> list:
    query = _for(branch_id) | ({} if show == "all" else {"status": DONE if show == DONE else NEW})
    return list(db[SUGGESTIONS].find(query).sort([("created_at", -1), ("_id", 1)]).limit(limit))


def waiting(db, branch_id: str) -> int:
    return db[SUGGESTIONS].count_documents(_for(branch_id) | {"status": NEW})


def done(db, suggestion_id, branch_id: str, *, by: str, now_fn=now_pkt) -> None:
    now = now_fn()
    changed = db[SUGGESTIONS].update_one(_for(branch_id) | {"_id": str(suggestion_id or ""), "status": NEW},
                                         {"$set": {"status": DONE, "done_at": iso(now), "done_by": by}})
    if changed.modified_count != 1:
        raise SuggestionError("This suggestion was not found, or somebody has already done it.", 404)
    activity.log(db, "suggestion.done", by=by, branch_id=branch_id, ref=str(suggestion_id), now=now)


def forget(db, phone: str) -> None:
    """The account was deleted: the text stays, without the number."""
    db[SUGGESTIONS].update_many({"phone": phone}, {"$set": {"phone": None}})
