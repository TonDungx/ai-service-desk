"""The public web chat, and the page a contractor opens from a link."""
import base64
import io
import re
import secrets
import threading
from collections import Counter
from datetime import date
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
MAX_SCANS = 20  # cameras and the usual tools write 1 to 10; each one more costs as much time as the first
PHOTO_WAIT = 2.0  # seconds
_one_at_a_time = threading.Lock()
_queue = threading.BoundedSemaphore(4)  # one being unpacked and three waiting, so photos never use up the server's threads
_MARKER = re.compile(rb"\xff+([^\x00\x01\xff\xd0-\xd7])")  # the others stand alone or belong to the picture data
Text = Annotated[str, BeforeValidator(text.clean)]


class Busy(Exception):
    pass


def scans(jpeg: bytes) -> int:
    """Count the passes over the picture that a decoder would make. Skips each header by its length, because a
    phone's own data in there can hold any bytes."""
    n, at = 0, 2
    while (m := _MARKER.search(jpeg, at)) and m[1] != b"\xd9":
        n += m[1] == b"\xda"
        at = m.end() + int.from_bytes(jpeg[m.end():m.end() + 2], "big")
    return n


def check_photo(data: bytes) -> str:
    """Decode the whole picture, because the first bytes alone prove nothing. Returns its type.

    A small file can unpack to hundreds of megabytes or keep the processor busy for minutes, so the header is
    checked first and only one picture is unpacked at a time. Raises Busy when that takes too long."""
    unreadable = HTTPException(400, "This photo could not be opened. Use a JPEG or PNG.")
    try:
        picture = Image.open(io.BytesIO(data), formats=("JPEG", "PNG"))  # reads the header only
    except Exception:  # Pillow raises many kinds of error for broken files
        raise unreadable
    if picture.width * picture.height > MAX_PIXELS:
        raise HTTPException(400, f"This photo has too many pixels. The limit is {MAX_PIXELS // 1_000_000} megapixels, "
                                 "so send a smaller copy.")
    if picture.format != "PNG" and scans(data) > MAX_SCANS:
        raise unreadable
    if not _queue.acquire(blocking=False):
        raise Busy
    try:
        if not _one_at_a_time.acquire(timeout=PHOTO_WAIT):
            raise Busy
        try:
            picture.draft(None, (1, 1))  # JPEG: unpack at 1/8 of the size, still reading every byte
            picture.load()
        except Exception:
            raise unreadable
        finally:
            _one_at_a_time.release()
    finally:
        _queue.release()
    return "image/png" if picture.format == "PNG" else "image/jpeg"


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


_tries: Counter = Counter()


def tries(viewer: str) -> int:
    """Everything this visitor sent today, also what was refused or sent twice, which the database does not show.
    Kept in memory: each server process counts for itself, and a restart forgets."""
    today = date.today()
    if _tries["day"] != today.toordinal():
        _tries.clear()
        _tries["day"] = today.toordinal()
    _tries[viewer] += 1
    return _tries[viewer]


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
    emergency, limit = text.is_emergency(msg.body), 10 * int(env("DAILY_MESSAGE_LIMIT", "10"))
    with tx() as conn:
        # The daily limit only stops AI calls. This one stops filling the database. Never the words of an
        # emergency, and never what comes after one: "5 Pine Court, second floor" may be the message that matters.
        known = inbox.is_known(conn, "web", str(msg.id))
        full = tries(viewer) > limit or inbox.messages_today(conn, viewer) >= limit
        open_now = inbox.current_request(conn, "web", desk_chat)
        urgent = open_now and open_now["is_emergency"] and open_now["status"] not in inbox.CLOSED
    if known:
        return {"ok": True}  # a retry of something already stored
    emergency = emergency or bool(urgent)
    if full and not emergency:
        raise HTTPException(429, "Too many messages today. Please try again tomorrow. "
                                 "In an emergency, call your local emergency number.")

    def store():
        return inbox.receive("web", desk_chat, str(msg.id), "[photo]" if text.is_blank(msg.body) else msg.body, viewer)
    new = store() if emergency else None  # the alarm first: opening the photo takes time and can fail
    photo = lost = None
    if msg.photo and full:
        lost = "photo_dropped"
    elif msg.photo:
        try:
            data = base64.b64decode(msg.photo, validate=True)
            photo = (check_photo(data), data)
        except Busy:
            lost = "photo_busy"
        except (ValueError, HTTPException) as e:
            if not emergency:
                raise e if isinstance(e, HTTPException) else HTTPException(400, "The photo could not be read.")
            lost = "photo_bad"
    new = new or (None if emergency else store())
    if new and (photo or lost):
        inbox.add_photo("web", str(msg.id), photo, lost)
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
