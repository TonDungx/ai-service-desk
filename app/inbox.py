"""Everything that happens the moment a customer message arrives, before any AI is involved."""
from . import text
from .db import tx
from .settings import env

CLOSED = ["paid", "cancelled"]  # a message after these opens a new request
AI_READS = 2000  # characters of one message; the web chat allows no more, WhatsApp does
KEEP = 20_000  # far above what WhatsApp (4,096) and SMS (1,600) can send


def add_message(conn, request_id: int, sender: str, body: str) -> int:
    """Store an outgoing message and queue its delivery."""
    mid = conn.execute("insert into messages (request_id, sender, body) values (%s, %s, %s) returning id",
                       (request_id, sender, body)).fetchone()["id"]
    conn.execute("insert into outbox (request_id, template, message_id) values (%s, 'message', %s)",
                 (request_id, mid))
    return mid


def notice(conn, request_id: int, kind: str) -> None:
    add_message(conn, request_id, "system", text.NOTICES[kind][customer_language(conn, request_id)])


def hand_over(conn, request_id: int, kind: str) -> None:
    """Give the chat to staff and tell the customer why."""
    conn.execute("update requests set human_takeover = true, needs_person = true where id = %s", (request_id,))
    notice(conn, request_id, kind)


def customer_language(conn, request_id: int) -> str:
    rows = conn.execute("select body from messages where request_id = %s and sender = 'customer'", (request_id,))
    return text.language(" ".join(r["body"] for r in rows))


def current_request(conn, channel: str, customer_ref: str) -> dict | None:
    return conn.execute(
        "select * from requests where channel = %s and customer_ref = %s order by id desc limit 1",
        (channel, customer_ref)).fetchone()


def messages_today(conn, viewer_key: str) -> int:
    return conn.execute(
        """select count(*) as n from messages m join requests r on r.id = m.request_id
           where r.viewer_key = %s and m.sender = 'customer' and m.created_at >= date_trunc('day', now())""",
        (viewer_key,)).fetchone()["n"]


def receive(channel: str, customer_ref: str, provider_id: str, body: str,
            viewer_key: str | None = None) -> int | None:
    """Store one customer message exactly once. Returns the request id, or None for a duplicate."""
    provider_id, customer_ref = f"{channel}:{text.clean(provider_id)}", text.clean(customer_ref)
    body = text.clean(body).strip()
    urgent = text.is_emergency(body)  # on the whole message, before anything is cut
    if len(body) > KEEP:
        body = f"{body[:KEEP]}\n[{len(body) - KEEP} more characters were not stored]"
    if text.is_blank(body):
        body = "[empty message]"
    with tx("customer") as conn:
        # One at a time per customer, so two quick messages cannot open two requests.
        conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"{channel}:{customer_ref}",))
        if conn.execute("select 1 from messages where provider_id = %s", (provider_id,)).fetchone():
            return None
        req = current_request(conn, channel, customer_ref)
        if req is None or req["status"] in CLOSED:
            req = conn.execute(
                "insert into requests (channel, customer_ref, viewer_key) values (%s, %s, %s) returning *",
                (channel, customer_ref, viewer_key or customer_ref)).fetchone()
        rid = req["id"]
        mid = conn.execute("insert into messages (request_id, provider_id, sender, body) "
                           "values (%s, %s, 'customer', %s) returning id", (rid, provider_id, body)).fetchone()["id"]

        # Keywords first, in this same transaction: this works even when the AI is down.
        takeover = req["human_takeover"]
        if urgent and not (req["is_emergency"] and takeover):
            conn.execute("update requests set is_emergency = true where id = %s", (rid,))
            hand_over(conn, rid, "emergency")
            takeover = True
        elif not takeover and req["status"] != "requested":
            # Intake is over. "Yes, I accept the quote" needs somebody who can act on it.
            hand_over(conn, rid, "handoff")
            takeover = True
        elif not takeover and len(body) > AI_READS:
            hand_over(conn, rid, "handoff")  # the AI would miss the end of it
            takeover = True
        elif not takeover and messages_today(conn, req["viewer_key"]) > int(env("DAILY_MESSAGE_LIMIT", "10")):
            hand_over(conn, rid, "limit")
            takeover = True
        if takeover:  # a person has this chat, so there is nothing for the AI to do
            conn.execute("update messages set processed_at = now() where id = %s", (mid,))
            conn.execute("update requests set needs_person = true where id = %s", (rid,))
    return rid


def is_known(conn, channel: str, provider_id: str) -> bool:
    return bool(conn.execute("select 1 from messages where provider_id = %s", (f"{channel}:{provider_id}",)).fetchone())


def add_photo(channel: str, provider_id: str, photo: tuple[str, bytes] | None, lost: str | None) -> None:
    """Attach a photo to a stored message, or tell the customer why it was `lost`."""
    with tx("customer") as conn:
        m = conn.execute("select id, request_id from messages where provider_id = %s", (f"{channel}:{provider_id}",)).fetchone()
        if photo:
            conn.execute("insert into attachments (message_id, mime, data) values (%s, %s, %s)", (m["id"], *photo))
        else:
            notice(conn, m["request_id"], lost)
