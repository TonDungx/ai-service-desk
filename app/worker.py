"""Answers customer messages with the AI, and delivers the outbox. Run: python -m app.worker"""
import logging
import time

from . import text
from .agent import llm, output_guard, prompt, tools
from .channels import sms, web, whatsapp
from .channels.base import SendError
from .db import become_ai, pool, tx
from .inbox import customer_language, hand_over
from .settings import channel_mode, env

log = logging.getLogger("desk")
MAX_ROUNDS = 5
MAX_ATTEMPTS = 3
SAVE_ONLY = tools.TOOLS[:1]
NUDGE = ("Before the customer gets an answer: call save_details with every fact in the customer's messages (problem, "
         "address, preferred time) that is not saved yet. If there is none, write: none")
CHANNELS = {"web": web, "whatsapp": whatsapp, "sms": sms}


def ask_ai(request: dict, history: list[dict], usage: dict | None = None) -> tuple[str, str]:
    """Run the tool loop. Returns ('reply', text) or ('escalated', ''). Raises LLMError."""
    messages = prompt.build(request, history)
    said = " ".join(m["body"] for m in history if m["sender"] == "customer")
    deadline = time.monotonic() + float(env("LLM_TIMEOUT", "90"))
    # Small models often answer without saving what they were told, or write the tool call as text.
    # So the first answer that comes without a save waits as a draft for one round that offers only save_details.
    # If that round saves something, the model answers again knowing it; otherwise the draft goes out.
    offered, draft, save_asked = tools.TOOLS, "", False
    for _ in range(MAX_ROUNDS):
        left = deadline - time.monotonic()
        if left <= 0:
            break
        result = llm.chat(messages, offered, left)
        if usage is not None:
            for k in ("tokens_in", "tokens_out"):
                usage[k] = usage.get(k, 0) + result[k]
            usage["calls"] = usage.get("calls", 0) + 1
        reply = result["message"]
        messages.append(reply)
        calls, question, saved = reply.get("tool_calls") or [], "", False
        if not calls and offered is tools.TOOLS:
            question = (reply.get("content") or "").strip()
        for call in calls:
            name, args = call["function"]["name"], call["function"].get("arguments") or {}
            if name == "save_details":
                output, saved, save_asked = tools.save_details(request["id"], args, said), True, True
            elif name == "escalate":
                tools.escalate(request["id"], args)
                return "escalated", ""
            elif name == "ask_customer" and str(args.get("question") or "").strip():
                question, output = str(args["question"]).strip(), "Waiting."
            else:
                output = f"There is no tool {name} with these arguments."
            messages.append({"role": "tool", "tool_name": name, "tool_call_id": call.get("id"), "content": output})
        if output_guard.check(question) != "internal text":
            draft = question or draft
        if save_asked and draft and (question or not saved):
            return "reply", draft
        if save_asked:
            offered = tools.TOOLS
        else:
            offered, save_asked = SAVE_ONLY, True
            messages.append({"role": "system", "content": NUDGE})
    if draft:
        return "reply", draft
    raise llm.LLMError("no answer within the round or time limit")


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
    waiting = [m["id"] for m in history if m["sender"] == "customer" and m["processed_at"] is None]
    if not waiting:
        return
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
    held = output_guard.check(reply) if outcome == "reply" else None

    # The reply, its delivery and "message handled" are saved together or not at all.
    with tx() as conn:
        conn.execute("update messages set processed_at = now() where id = any(%s)", (waiting,))
        taken = conn.execute("select human_takeover from requests where id = %s for update",
                             (request_id,)).fetchone()["human_takeover"]
        if outcome == "skip":
            return
        if outcome == "escalated":
            now = conn.execute("select is_emergency from requests where id = %s", (request_id,)).fetchone()
            hand_over(conn, request_id, "emergency" if now["is_emergency"] else "handoff")
            return
        if taken:  # a person stepped in while the AI was thinking: let them do the talking
            return
        if outcome == "ai_down":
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


def deliver_one() -> bool:
    """Send the oldest due outbox row. Returns False when there is none.

    ponytail: at least once. If the process dies between the send and the commit, the customer gets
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
