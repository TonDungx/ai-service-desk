"""The public web chat, and the page a contractor opens from a link."""
import base64
import io
import secrets
import threading
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, HTTPException, Request, Response
from PIL import Image
from pydantic import BaseModel, BeforeValidator, Field

from .. import inbox, security, text, worker
from ..channels import web
from ..db import tx
from ..settings import channel_mode, env, flag, is_production, llm_mode

router = APIRouter(prefix="/api")
MAX_PHOTO = 2_000_000
MAX_PIXELS = 13_000_000  # a 12 megapixel phone photo fits. The web chat sends at most 1280 x 1280
_one_at_a_time = threading.Lock()
Text = Annotated[str, BeforeValidator(text.clean)]


def check_photo(data: bytes) -> str:
    """Decode the whole picture, because the first bytes alone prove nothing. Returns its type.

    A small file can unpack to hundreds of megabytes, so the size in the header is checked first, and
    only one picture is unpacked at a time."""
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG")) as picture:  # reads the header only
            small = picture.width * picture.height <= MAX_PIXELS
            # A normal progressive JPEG has about ten scans. Thousands would keep the processor busy for minutes.
            if small and (picture.format == "PNG" or data.count(b"\xff\xda") <= 100):
                picture.draft(None, (1, 1))  # JPEG: unpack at 1/8 of the size, still reading every byte
                with _one_at_a_time:
                    picture.load()
                return "image/png" if picture.format == "PNG" else "image/jpeg"
    except Exception:  # Pillow raises many kinds of error for broken files
        small = True
    raise HTTPException(400, "This photo could not be opened. Use a JPEG or PNG." if small else
                        f"This photo has too many pixels. The limit is {MAX_PIXELS // 1_000_000} megapixels, so send a smaller copy.")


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
def read_chat(desk_chat: str | None = Cookie(None)):
    if not web.verify(desk_chat):  # the first message sets the cookie; doing it here too would race with that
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
        return request.client.host  # not reached through a normal start, see check_startup
    return cookie  # on your own machine every visitor has the same address


class ChatMessage(BaseModel):
    id: UUID  # made by the browser, so a retry is not stored twice
    body: Text = Field("", max_length=2000)
    photo: str | None = Field(None, max_length=MAX_PHOTO * 4 // 3 + 4)  # base64


@router.post("/chat")
def send_chat(msg: ChatMessage, request: Request, response: Response, desk_chat: str | None = Cookie(None)):
    if text.is_blank(msg.body) and not msg.photo:
        raise HTTPException(400, "Write a message or attach a photo.")
    if not web.verify(desk_chat):
        desk_chat = security.first_chat(str(msg.id))
        set_cookie(response, "desk_chat", desk_chat, 30 * 86400)
    viewer = security.pseudonym(visitor(request, desk_chat))
    with tx() as conn:
        # The daily limit only stops AI calls. This one stops filling the database. Never the words of an
        # emergency, and never what comes after one: "5 Pine Court, second floor" may be the message that matters.
        full = inbox.messages_today(conn, viewer) >= 10 * int(env("DAILY_MESSAGE_LIMIT", "10"))
        open_now = inbox.current_request(conn, "web", desk_chat)
        urgent = open_now and open_now["is_emergency"] and open_now["status"] not in inbox.CLOSED
    if full and not urgent and not text.is_emergency(msg.body):
        raise HTTPException(429, "Too many messages today. Please try again tomorrow. "
                                 "In an emergency, call your local emergency number.")
    photo = None
    if msg.photo and not full:
        try:
            data = base64.b64decode(msg.photo, validate=True)
        except ValueError:
            raise HTTPException(400, "The photo could not be read.")
        photo = (check_photo(data), data)
    inbox.receive("web", desk_chat, str(msg.id), "[photo]" if text.is_blank(msg.body) else msg.body, viewer, photo,
                  photo_dropped=bool(msg.photo and full))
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
