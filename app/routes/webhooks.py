"""Provider webhooks: check the signature, store, answer 200. The worker does the rest."""
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool

from .. import inbox, worker
from ..channels import sms, whatsapp
from ..settings import env, flag

router = APIRouter(prefix="/webhooks")


def read(parse, raw: bytes) -> list:
    try:
        return parse(raw)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(400, "not a message this app understands")


def store(channel: str, incoming: list) -> None:
    for m in incoming:
        inbox.receive(channel, m.customer_ref, m.provider_id, m.body)
    if flag("INLINE_WORKER"):
        worker.run_once()


@router.get("/whatsapp")
def whatsapp_subscribe(mode: str = Query("", alias="hub.mode"), token: str = Query("", alias="hub.verify_token"),
                       challenge: str = Query("", alias="hub.challenge")):
    if mode != "subscribe" or not env("WHATSAPP_VERIFY_TOKEN") or token != env("WHATSAPP_VERIFY_TOKEN"):
        raise HTTPException(403, "wrong verify token")
    return Response(challenge, media_type="text/plain")


@router.post("/whatsapp")
async def whatsapp_message(request: Request):
    raw = await request.body()
    if not whatsapp.verify(raw, request.headers.get("x-hub-signature-256")):
        raise HTTPException(403, "bad signature")
    await run_in_threadpool(store, "whatsapp", read(whatsapp.parse, raw))
    return {"ok": True}


@router.post("/sms")
async def sms_message(request: Request):
    raw = await request.body()
    # Behind a tunnel the app sees another host, so the signed URL comes from the settings.
    url = env("PUBLIC_API_URL").rstrip("/") + request.url.path
    if not sms.verify(url, raw, request.headers.get("x-twilio-signature")):
        raise HTTPException(403, "bad signature")
    await run_in_threadpool(store, "sms", read(sms.parse, raw))
    return Response("<Response/>", media_type="text/xml")
