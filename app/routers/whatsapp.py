"""The address Meta calls for the WhatsApp chatbot (docs/WHATSAPP.md).

    GET  /whatsapp/webhook   Meta checks once that this address is ours (it sends our WHATSAPP_VERIFY_TOKEN back)
    POST /whatsapp/webhook   every customer message. We check Meta's signature, answer "OK" at once (Meta re-sends a
                             message when the answer is slow), and THEN let the bot answer the customer.
"""
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pymongo.database import Database

from chatbot import whatsapp_bot

from .. import config
from .. import whatsapp as wa
from ..db import get_db
from .chat import get_chat_llm

router = APIRouter(prefix="/whatsapp", tags=["WhatsApp"])
MAX_BODY = 1024 * 1024


@router.get("/webhook", response_class=PlainTextResponse, summary="Meta checks the webhook address (once, at setup)")
def verify(mode: str = Query("", alias="hub.mode"), token: str = Query("", alias="hub.verify_token"),
           challenge: str = Query("", alias="hub.challenge")):
    if not config.WHATSAPP_VERIFY_TOKEN:
        raise HTTPException(503, "Set WHATSAPP_VERIFY_TOKEN in .env first.")
    if mode == "subscribe" and token == config.WHATSAPP_VERIFY_TOKEN:
        return challenge
    raise HTTPException(403, "The verify token does not match WHATSAPP_VERIFY_TOKEN.")


@router.post("/webhook", summary="Meta sends customer messages here")
async def incoming(request: Request, background: BackgroundTasks, db: Database = Depends(get_db),
                   llm=Depends(get_chat_llm)):
    if not wa.enabled():
        return {"ok": True, "ignored": "WHATSAPP_ENABLED is false"}     # "OK", so Meta does not keep re-sending
    if not config.WHATSAPP_APP_SECRET:
        raise HTTPException(503, "Set WHATSAPP_APP_SECRET in .env first.")
    if int(request.headers.get("content-length") or 0) > MAX_BODY:
        raise HTTPException(413, "Too big.")
    body = await request.body()
    if len(body) > MAX_BODY:
        raise HTTPException(413, "Too big.")
    if not wa.signature_ok(body, request.headers.get("x-hub-signature-256")):
        raise HTTPException(401, "The signature does not match: this did not come from Meta.")
    try:
        payload = await request.json()
    except ValueError:
        raise HTTPException(400, "Not JSON.")
    messages = wa.parse(payload)
    background.add_task(whatsapp_bot.process, db, llm, messages)
    return {"ok": True, "messages": len(messages)}
