"""Answers customer messages with the AI, and delivers the outbox. Run: python -m app.worker"""
import logging
import re
import time

from . import text
from .agent import llm, output_guard, prompt, tools
from .channels import sms, web, whatsapp
from .channels.base import SendError
from .db import become_ai, pool, tx
from .inbox import CLOSED, customer_language, hand_over
from .settings import channel_mode, env

log = logging.getLogger("desk")
MAX_ROUNDS = 5
MAX_ATTEMPTS = 3
CHANNELS = {"web": web, "whatsapp": whatsapp, "sms": sms}


def ask_ai(request: dict, history: list[dict], usage: dict | None = None) -> tuple[str, str | dict]:
    """One AI turn. Returns ('reply', text) or ('escalated', the arguments of the call). Raises LLMError.

    First round: record the facts, with save_details as the only choice, because a small model that may
    choose often forgets. Later rounds: ask_customer or escalate, knowing what is saved and what is missing.
    """
    deadline = time.monotonic() + float(env("LLM_TIMEOUT", "90"))

    def chat(messages: list[dict], offered: list[dict], force: bool = False) -> dict:
        left = deadline - time.monotonic()
        if left <= 0:
            raise llm.LLMError("out of time")
        result = llm.chat(messages, offered, left, force)
        if usage is not None:
            usage["calls"] = usage.get("calls", 0) + 1
            for k in ("tokens_in", "tokens_out"):
                usage[k] = usage.get(k, 0) + result[k]
        return result["message"]

    for call in chat(prompt.extract(history), tools.SAVE, force=True).get("tool_calls") or []:
        if call["function"]["name"] == "save_details":
            facts = call["function"].get("arguments") or {}
            tools.save_details(request["id"], facts, prompt.said(history))
            if facts.get("is_emergency") is True:
                return "escalated", {"reason": facts.get("details") or "Danger", "is_emergency": True}
    with tx() as conn:
        request = conn.execute("select * from requests where id = %s", (request["id"],)).fetchone()

    messages = prompt.talk(request, history)
    for _ in range(MAX_ROUNDS - 1):
        reply = chat(messages, tools.TALK)
        messages.append(reply)
        calls = reply.get("tool_calls") or []
        said = [] if calls else [(reply.get("content") or "").strip()]
        for call in calls:
            name, args = call["function"]["name"], call["function"].get("arguments") or {}
            if name == "escalate":
                return "escalated", args
            if name == "ask_customer":
                said.append(str(args.get("question") or "").strip())
            messages.append({"role": "tool", "tool_name": name, "tool_call_id": call.get("id"), "content": "Not sent."})
        # The model sometimes writes the escalate call as text. A person is always a safe outcome, so honour it.
        written = re.match(r"\W*escalate\W*[({]", said[0]) if said and not calls else None
        if written:
            return "escalated", {
                "reason": (re.search(r'"reason":\s*"([^"]+)', said[0]) or [None, "The assistant asked for a person"])[1],
                "is_emergency": bool(re.search(r'"is_emergency":\s*true', said[0], re.I))}
        # Any other tool syntax written as text is not an answer. Plain text is.
        said = [t for t in said if t and output_guard.check(t) != "internal text"]
        if said:
            return "reply", said[-1]
        messages.append({"role": "system", "content": "Nothing was sent. Use ask_customer or escalate."})
    raise llm.LLMError(f"no usable answer within the round limit, last: {str(reply)[:200]}")


def answer(request_id: int, usage: dict | None = None) -> None:
    """Handle every waiting message of one request."""
    with pool().connection() as lock:
        lock.autocommit = True
        # Session lock: one AI turn per request at a time. Freed by the server if this process dies,
        # and the messages then still count as waiting.
        lock.execute("select pg_advisory_lock(3, %s)", (request_id,))
        try:
            _answer(request_id, usage)
        finally:
            lock.execute("select pg_advisory_unlock(3, %s)", (request_id,))
            lock.autocommit = False  # the connection goes back to the pool


def _answer(request_id: int, usage: dict | None) -> None:
    with tx() as conn:
        request = conn.execute("select * from requests where id = %s", (request_id,)).fetchone()
        history = conn.execute("select id, sender, body, processed_at from messages where request_id = %s "
                               "and held_reason is null order by id", (request_id,)).fetchall()
    unanswered = [m for m in history if m["sender"] == "customer" and m["processed_at"] is None]
    if not unanswered:
        return
    waiting = [m["id"] for m in unanswered]
    outcome, reply = "skip", ""
    if not request["human_takeover"]:
        try:
            outcome, reply = ask_ai(request, history, usage)
        except llm.LLMError as e:
            log.warning("request=%s AI unavailable: %s", request_id, e)
            outcome = "ai_down"
        except Exception:  # a bug or odd model output must still end with a person, not silence
            log.exception("request=%s AI turn failed", request_id)
            outcome = "ai_down"
    held = output_guard.check(reply, "\n".join(m["body"] for m in unanswered)) if outcome == "reply" else None

    # The reply, its delivery and "message handled" are saved together or not at all.
    with tx() as conn:
        now = conn.execute("select * from requests where id = %s for update", (request_id,)).fetchone()
        staff_acted = now["staff_actions"] != request["staff_actions"]
        with_ai = not now["human_takeover"]
        if staff_acted and with_ai and now["status"] == "requested" and outcome != "escalated":
            return  # staff took the chat and gave it back: the messages keep waiting for a fresh answer
        conn.execute("update messages set processed_at = now() where id = any(%s)", (waiting,))
        if outcome == "skip":
            return
        if outcome == "escalated":
            tools.escalate(conn, request_id, reply)
            # The customer may have heard it already, from the keyword check on a message sent meanwhile.
            told = conn.execute("select 1 from messages where request_id = %s and sender = 'system' and id > %s limit 1",
                                (request_id, history[-1]["id"])).fetchone()
            if tools.is_danger(reply) and not request["is_emergency"] and not told:
                hand_over(conn, request_id, "emergency")  # danger is worth repeating, whatever staff just did
            elif with_ai and now["status"] == request["status"] and not told:
                hand_over(conn, request_id, "handoff")
            elif with_ai and now["status"] not in CLOSED:  # the customer has heard from us, but not about this
                conn.execute("update requests set needs_person = true where id = %s", (request_id,))
            return
        if staff_acted or now["human_takeover"] or now["status"] != request["status"]:
            return  # a person stepped in while the AI was thinking: let them do the talking
        if outcome == "ai_down":
            tools.note(conn, request_id, "The AI was unavailable and has not checked this chat for danger. "
                                         "Only the word list has.")
            hand_over(conn, request_id, "ai_down")
            return
        become_ai(conn, request_id)
        mid = conn.execute("insert into messages (request_id, sender, body, held_reason) values (%s, 'ai', %s, %s) "
                           "returning id", (request_id, reply[:2000], held)).fetchone()["id"]
        conn.execute("reset role")
        if held:
            hand_over(conn, request_id, "handoff")
        else:
            conn.execute("insert into outbox (request_id, template, message_id) values (%s, 'message', %s)",
                         (request_id, mid))
            if output_guard.hands_over(reply):  # it said so without calling the tool, so do it here
                conn.execute("update requests set human_takeover = true, needs_person = true where id = %s", (request_id,))


def deliver_one() -> bool:
    """Send the oldest due outbox row. Returns False when there is none.

    Delivery is at least once. If the process dies between the send and the commit, the customer gets
    the message twice; use the provider's idempotency key if that ever matters.
    """
    with tx() as conn:
        row = conn.execute(
            """select * from outbox where sent_at is null and
                 (attempts = 0 or (attempts < %s and last_attempt_at < now() - interval '30 seconds'))
               order by id limit 1 for update skip locked""", (MAX_ATTEMPTS,)).fetchone()
        if row is None:
            return False
        req = conn.execute("select * from requests where id = %s", (row["request_id"],)).fetchone()
        template = None if row["template"] == "message" else row["template"]
        mode = channel_mode(req["channel"])
        try:
            if template == "booking_confirmed" and req["status"] not in ("confirmed", "completed", "paid"):
                raise SendError("not sent: the booking is no longer confirmed")
            if template == "quote_sent" and req["status"] not in ("quoted", "approved", "contractor_accepted"):
                raise SendError(f"not sent: the request is already {req['status']}")
            if mode == "off":
                raise SendError(f"{req['channel']} is not configured")
            if template:
                body = text.render(template, customer_language(conn, req["id"]), req)
            else:
                body = conn.execute("select body from messages where id = %s", (row["message_id"],)).fetchone()["body"]
            if mode == "live":
                late = req["channel"] == "whatsapp" and conn.execute(
                    "select max(created_at) < now() - interval '24 hours' as late from messages "
                    "where request_id = %s and sender = 'customer'", (req["id"],)).fetchone()["late"]
                if late and not template:
                    raise SendError("WhatsApp allows only approved templates 24 hours after the customer's last message")
                CHANNELS[req["channel"]].send(req["customer_ref"], body, template if late else None)
        except SendError as e:
            log.warning("request=%s outbox=%s failed: %s", req["id"], row["id"], e)
            conn.execute("update outbox set attempts = attempts + 1, last_attempt_at = now(), last_error = %s "
                         "where id = %s", (str(e)[:500], row["id"]))
            return True
        if template:
            conn.execute("insert into messages (request_id, sender, body) values (%s, 'system', %s)", (req["id"], body))
        conn.execute("update outbox set sent_at = now(), attempts = attempts + 1, last_error = null, simulated = %s "
                     "where id = %s", (mode == "simulated", row["id"]))
        return True


def waiting_requests() -> list[int]:
    with tx() as conn:
        return [r["request_id"] for r in conn.execute(
            "select request_id, min(id) from messages where sender = 'customer' and processed_at is null "
            "group by request_id order by min(id)")]


def run_once() -> None:
    while deliver_one():
        pass
    for rid in waiting_requests():
        answer(rid)
        while deliver_one():
            pass


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log.info("worker started")
    while True:
        try:
            run_once()
        except Exception:  # e.g. the database restarted; keep the worker alive
            log.exception("worker round failed")
            time.sleep(3)
        time.sleep(0.5)


if __name__ == "__main__":
    main()
