"""The dispatch board. Every status change goes through the database trigger."""
import hmac
from typing import Annotated

import psycopg
from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import AfterValidator, BaseModel, Field

from .. import inbox, security, text, worker
from ..db import tx
from ..settings import env, flag
from .chat import Text, photo_response, set_cookie

HOURS_12 = 12 * 3600


def _filled(value: str) -> str:
    if text.is_blank(value):
        raise ValueError("write something first")
    return value.strip()


Filled = Annotated[Text, AfterValidator(_filled)]  # more than spaces


def staff_name(desk_staff: str | None = Cookie(None)) -> str:
    claims = security.unsign("staff", desk_staff)
    if not claims:
        raise HTTPException(401, "Sign in first.")
    return claims["name"]


public = APIRouter(prefix="/api/staff")
router = APIRouter(prefix="/api/staff", dependencies=[Depends(staff_name)])


class Login(BaseModel):
    name: Filled = Field(max_length=60)
    password: Text


# One shared password and no lockout, which is enough for a demo. Use real accounts (Supabase Auth) before real customers.
@public.post("/login")
def login(body: Login, response: Response):
    expected = env("STAFF_PASSWORD")
    if not expected or not hmac.compare_digest(body.password.encode(), expected.encode()):
        raise HTTPException(401, "Wrong password.")
    set_cookie(response, "desk_staff", security.sign("staff", HOURS_12, name=body.name), HOURS_12)
    return {"ok": True}


@public.post("/demo")
def demo_login(response: Response):
    if not flag("DEMO_LOGIN"):
        raise HTTPException(404, "The demo sign-in is off.")
    set_cookie(response, "desk_staff", security.sign("staff", HOURS_12, name="Demo"), HOURS_12)
    return {"ok": True}


@public.post("/logout")
def logout(response: Response):
    response.delete_cookie("desk_staff")
    return {"ok": True}


@router.get("/requests")
def list_requests():
    with tx() as conn:
        return conn.execute(
            """select r.id, r.channel, r.category, r.address, r.is_emergency, r.human_takeover, r.needs_person, r.status, r.created_at,
                      m.body as last_body, m.created_at as last_at,
                      exists (select 1 from outbox o where o.request_id = r.id and o.sent_at is null
                              and o.attempts > 0) as send_failed
               from requests r
               left join lateral (select body, created_at from messages
                                  where request_id = r.id and held_reason is null order by id desc limit 1) m on true
               order by (r.is_emergency and r.status in ('requested','quoted','approved','contractor_accepted')) desc,
                        coalesce(m.created_at, r.created_at) desc
               limit 200""").fetchall()


@router.get("/requests/{rid}")
def read_request(rid: int):
    with tx() as conn:
        req = conn.execute(
            "select id, channel, case channel when 'web' then 'web visitor' else customer_ref end as customer, category, "
            "address, details, preferred_time, is_emergency, human_takeover, quote_cents, contractor, status, created_at "
            "from requests where id = %s", (rid,)).fetchone()
        if req is None:
            raise HTTPException(404, "No such request.")
        messages = conn.execute(
            """select m.id, m.sender, m.body, m.held_reason, m.created_at, a.id as photo_id,
                      o.id as outbox_id, o.sent_at, o.attempts, o.last_error, o.simulated
               from messages m left join attachments a on a.message_id = m.id
               left join outbox o on o.message_id = m.id
               where m.request_id = %s order by m.id""", (rid,)).fetchall()
        # Template rows have no message until they are delivered.
        unsent = conn.execute("select id, template, attempts, last_error from outbox where request_id = %s "
                              "and sent_at is null and message_id is null order by id", (rid,)).fetchall()
        log = conn.execute("select actor, old_status, new_status, at from audit_log where request_id = %s order by id",
                           (rid,)).fetchall()
        moves = [r["to_status"] for r in conn.execute(
            "select to_status from allowed_transitions where from_status = %s", (req["status"],))]
    link = (security.sign("job", 7 * 86400, id=rid, contractor=req["contractor"])
            if req["status"] == "approved" and req["contractor"] else None)
    return {**req, "messages": messages, "unsent": unsent, "audit": log, "moves": moves, "job_token": link}


@router.get("/photos/{photo_id}")
def staff_photo(photo_id: int):
    with tx() as conn:
        return photo_response(conn.execute("select mime, data from attachments where id = %s", (photo_id,)).fetchone())


def change(rid: int, name: str, sql: str, params: tuple, refused: str, then=None) -> dict:
    """One guarded update. A rule broken in the database becomes a 409 with the database's own words."""
    try:
        with tx(f"staff {name}") as conn:
            if not conn.execute(sql, (*params, rid)).fetchone():
                raise HTTPException(409, refused)
            conn.execute("update requests set needs_person = false, staff_actions = staff_actions + 1 where id = %s", (rid,))
            if then:
                then(conn)
    except psycopg.errors.RaiseException as e:
        raise HTTPException(409, f"The database refused this: {e.diag.message_primary}")
    if flag("INLINE_WORKER"):
        worker.run_once()
    return {"ok": True}


def queue(rid: int, template: str):
    return lambda conn: conn.execute("insert into outbox (request_id, template) values (%s, %s)", (rid, template))


class Reply(BaseModel):
    text: Filled = Field(max_length=2000)


class Quote(BaseModel):
    cents: int = Field(gt=0, le=100_000_000)


class Contractor(BaseModel):
    name: Filled = Field(max_length=80)


class Takeover(BaseModel):
    on: bool


class Status(BaseModel):
    to: Text


@router.post("/requests/{rid}/reply")
def reply(rid: int, body: Reply, name: str = Depends(staff_name)):
    return change(rid, name, "update requests set human_takeover = true where id = %s returning id", (),
                  "No such request.", lambda conn: inbox.add_message(conn, rid, "staff", body.text))


@router.post("/requests/{rid}/takeover")
def takeover(rid: int, body: Takeover, name: str = Depends(staff_name)):
    return change(rid, name, "update requests set human_takeover = %s where id = %s returning id", (body.on,),
                  "No such request.")


@router.post("/requests/{rid}/quote")
def quote(rid: int, body: Quote, name: str = Depends(staff_name)):
    return change(rid, name, "update requests set quote_cents = %s, status = 'quoted' "
                  "where id = %s and status = 'requested' returning id", (body.cents,),
                  "A quote can only be sent for a new request.", queue(rid, "quote_sent"))


@router.post("/requests/{rid}/contractor")
def assign(rid: int, body: Contractor, name: str = Depends(staff_name)):
    return change(rid, name, "update requests set contractor = %s where id = %s and status = 'approved' returning id",
                  (body.name,), "A contractor can only be chosen after the quote is approved.")


@router.post("/requests/{rid}/status")
def set_status(rid: int, body: Status, name: str = Depends(staff_name)):
    # 'confirmed' queues its own message inside the trigger, so it is not queued here.
    return change(rid, name, "update requests set status = %s where status <> %s and id = %s returning id",
                  (body.to, body.to), "The request already has this status.", queue(rid, "cancelled") if body.to == "cancelled" else None)


@router.post("/outbox/{oid}/retry")
def retry(oid: int):
    with tx() as conn:
        if not conn.execute("update outbox set attempts = 0 where id = %s and sent_at is null returning id",
                            (oid,)).fetchone():
            raise HTTPException(409, "This message was already sent.")
    if flag("INLINE_WORKER"):
        worker.run_once()
    return {"ok": True}
