"""
/club - the page behind the QR stand on the counter, the stamp card, the suggestion box and the wheel (docs/HUB.md,
docs/STAMP_CARD.md). The rules are in app/hub.py, app/suggestions.py and app/rewards.py.

    GET  /club/hub?code=       branch, guest Wi-Fi (only with the code of a stand), Instagram, Google review link
    POST /club/suggestions     {text, phone?, code?}
    GET  /club/card            logged in: stamps, points, the QR code of the member, the friend link, is there a spin
    POST /club/spin            logged in: spin once for a completed order
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from pymongo.database import Database

from .. import abuse, config, hub, rewards, suggestions
from ..db import get_db
from .chat import client_ip, need_customer

router = APIRouter(prefix="/club", tags=["Customer app: stamp card and counter stand"])


def run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (suggestions.SuggestionError, rewards.RewardError) as exc:
        raise HTTPException(exc.status, str(exc))
    except abuse.LimitReached as exc:
        raise HTTPException(429, str(exc))


class SuggestionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=suggestions.MAX)
    phone: str | None = Field(None, max_length=20, description="Only when the guest wants an answer")
    code: str | None = Field(None, max_length=40, description="The code of the stand that was scanned")


@router.get("/hub", summary="The page behind the QR stand; the Wi-Fi only with the stand's code")
def hub_page(code: str | None = Query(None, max_length=40), db: Database = Depends(get_db)):
    return hub.for_customers(db, code)


@router.post("/suggestions", status_code=201, summary="The suggestion box: anonymous unless a phone number is typed")
def suggest(body: SuggestionIn, request: Request, db: Database = Depends(get_db)):
    stand = hub.by_code(db, body.code)
    # per day and connection: all guests on the restaurant's Wi-Fi share one address, so this is generous
    run(abuse.take_ip_try, db, ip=client_ip(request), kind="suggestion", per_day=config.SUGGESTIONS_PER_IP_DAY)
    run(suggestions.add, db, text=body.text, phone=body.phone, branch_id=stand["_id"] if stand else None)
    return {"saved": True}


@router.get("/card", summary="The stamp card (logged in)")
def card(account: dict = Depends(need_customer), db: Database = Depends(get_db)):
    return rewards.card(db, account["_id"])


@router.post("/spin", summary="Spin the wheel for a completed order (logged in); the server picks the prize")
def spin(account: dict = Depends(need_customer), db: Database = Depends(get_db)):
    return run(rewards.spin, db, account["_id"])
