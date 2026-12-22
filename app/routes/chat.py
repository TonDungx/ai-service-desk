"""The public web chat, and the page a contractor opens from a link."""
import base64
import binascii
import secrets
from uuid import UUID

from fastapi import APIRouter, Cookie, HTTPException, Request, Response
from pydantic import BaseModel, Field

from .. import inbox, security, worker
from ..channels import web
from ..db import tx
from ..settings import channel_mode, env, flag, is_production, llm_mode

router = APIRouter(prefix="/api")
MAX_PHOTO = 2_000_000
PHOTO_TYPES = {b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n\x1a\n": "image/png"}


def photo_response(row: dict | None) -> Response:
    if row is None:
        raise HTTPException(404, "no such photo")
    return Response(bytes(row["data"]), media_type=row["mime"],
                    headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"})


def set_cookie(response: Response, name: str, value: str, seconds: int) -> None:
    response.set_cookie(name, value, max_age=seconds, httponly=True, samesite="lax", secure=is_production())


@router.get("/config")
def config():
    return {"llm": llm_mode(), "channels": {c: channel_mode(c) for c in worker.CHANNELS},
            "demo_login": flag("DEMO_LOGIN")}


@router.get("/chat")
def read_chat(response: Response, desk_chat: str | None = Cookie(None)):
    if not web.verify(desk_chat):
        set_cookie(response, "desk_chat", secrets.token_urlsafe(32), 30 * 86400)
        return {"request": None, "messages": []}
    with tx() as conn:
        req = inbox.current_request(conn, "web", desk_chat)
        if req is None:
            return {"request": None, "messages": []}
        messages = conn.execute(
            """select m.id, m.sender, m.body, m.created_at, a.id as photo_id
               from messages m left join attachments a on a.message_id = m.id
               where m.request_id = %s and m.held_reason is null order by m.id""", (req["id"],)).fetchall()
        waiting = conn.execute("select 1 from messages where request_id = %s and sender = 'customer' "
                               "and processed_at is null limit 1", (req["id"],)).fetchone()
    return {"request": {k: req[k] for k in ("id", "status", "category", "address", "details", "preferred_time", "human_takeover",
                                            "is_emergency", "quote_cents", "contractor")},
            "messages": messages, "typing": bool(waiting)}


@router.post("/chat/new")
def new_chat(response: Response):
    set_cookie(response, "desk_chat", secrets.token_urlsafe(32), 30 * 86400)
    return {"ok": True}


def visitor(request: Request, cookie: str) -> str:
    """Who to count for the daily limits. Next.js passes on whatever X-Forwarded-For the visitor sent, so
    the header counts only when the host in front is known to set it (Vercel does)."""
    if flag("TRUST_PROXY"):
        return request.headers.get("x-forwarded-for", "").split(",")[-1].strip() or request.client.host
    if is_production():
        return request.client.host  # perhaps the proxy, shared by everyone: too strict beats no limit
    return cookie  # on your own machine every visitor has the same address


class ChatMessage(BaseModel):
    id: UUID  # made by the browser, so a retry is not stored twice
    body: str = Field("", max_length=2000)
    photo: str | None = Field(None, max_length=MAX_PHOTO * 4 // 3 + 4)  # base64


@router.post("/chat")
def send_chat(msg: ChatMessage, request: Request, desk_chat: str | None = Cookie(None)):
    if not web.verify(desk_chat):
        raise HTTPException(400, "Reload the page to start a chat.")
    photo = None
    if msg.photo:
        try:
            data = base64.b64decode(msg.photo, validate=True)
        except binascii.Error:
            raise HTTPException(400, "The photo could not be read.")
        mime = next((m for magic, m in PHOTO_TYPES.items() if data.startswith(magic)), None)
        if mime is None:
            raise HTTPException(400, "Use a JPEG or PNG photo.")
        photo = (mime, data)
    if not msg.body.strip() and not photo:
        raise HTTPException(400, "Write a message or attach a photo.")
    viewer = security.pseudonym(visitor(request, desk_chat))
    with tx() as conn:
        # The daily limit only stops AI calls. This one stops filling the database.
        if inbox.messages_today(conn, viewer) >= 10 * int(env("DAILY_MESSAGE_LIMIT", "10")):
            raise HTTPException(429, "Too many messages today. Please try again tomorrow.")
    inbox.receive("web", desk_chat, str(msg.id), msg.body.strip() or "[photo]", viewer, photo)
    if flag("INLINE_WORKER"):
        worker.run_once()
    return {"ok": True}


@router.get("/chat/photos/{photo_id}")
def chat_photo(photo_id: int, desk_chat: str | None = Cookie(None)):
    with tx() as conn:
        return photo_response(conn.execute(
            """select a.mime, a.data from attachments a join messages m on m.id = a.message_id
               join requests r on r.id = m.request_id
               where a.id = %s and r.channel = 'web' and r.customer_ref = %s""", (photo_id, desk_chat)).fetchone())


def job_for(conn, token: str) -> dict:
    claims = security.unsign("job", token)
    row = claims and conn.execute("select id, category, address, details, preferred_time, contractor, status from requests "
                                  "where id = %s and contractor = %s", (claims["id"], claims["contractor"])).fetchone()
    if not row:
        raise HTTPException(404, "This link has expired or the job was given to someone else.")
    return row


@router.get("/job/{token}")
def read_job(token: str):
    with tx() as conn:
        return job_for(conn, token)


@router.post("/job/{token}/accept")
def accept_job(token: str):
    with tx() as conn:
        job = job_for(conn, token)
        conn.execute("select set_config('app.actor', %s, true)", (f"contractor {job['contractor']}",))
        row = conn.execute("update requests set status = 'contractor_accepted' where id = %s and status = 'approved' "
                           "returning id", (job["id"],)).fetchone()
        if not row:
            raise HTTPException(409, "This job can no longer be accepted.")
    return {"ok": True}
