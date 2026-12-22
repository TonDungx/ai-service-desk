"""The AI's three tools. None of them can confirm or price anything, and none takes a request id."""
import re

from ..db import ai_tx, become_ai
from ..text import plain

CATEGORIES = ["plumbing", "electrical", "heating_cooling", "appliance", "carpentry", "painting", "cleaning", "other"]


FIELDS = ("category", "address", "details", "preferred_time")


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required}}}


TOOLS = [
    _tool("save_details", "Save what the customer has told us.", {
        # The model fills these top to bottom, and the order changes how well it does.
        # Of the four orders tried on evals/conversations.jsonl this one did best.
        "category": {"type": "string", "enum": CATEGORIES},
        "address": {"type": "string", "description": "Exactly as the customer wrote it. Leave out if not given."},
        "details": {"type": "string", "description": "The problem or the work wanted, in the customer's words."},
        "preferred_time": {"type": "string", "description": "Day and time that suit the customer, in their words."},
        "is_emergency": {"type": "boolean", "description": "True only if somebody could get hurt right now: gas, fire, "
                         "smoke, an electric shock, water near electricity, flooding, something about to fall, a person "
                         "hurt or trapped. False for ordinary leaks and faults."},
    }, []),
    _tool("ask_customer", "Send the customer one short message or question.", {
        "question": {"type": "string"},
    }, ["question"]),
    _tool("escalate", "Hand the chat to a person: danger, complaints, or questions about price, booking or status.", {
        "reason": {"type": "string"},
        "is_emergency": {"type": "boolean"},
    }, ["reason", "is_emergency"]),
]


SAVE, TALK = TOOLS[:1], TOOLS[1:]


def came_from_customer(value: str, customer_text: str, share: float) -> bool:
    """Small models fill gaps with inventions. Every number, and this share of the words, must be the customer's."""
    value, customer_text = plain(value), plain(customer_text)
    words, theirs = re.findall(r"\w+", value), set(re.findall(r"\w+", customer_text))
    numbers_ok = set(re.findall(r"\d+", value)) <= set(re.findall(r"\d+", customer_text))
    return bool(words) and numbers_ok and sum(w in theirs for w in words) >= len(words) * share


def save_details(request_id: int, args: dict, customer_text: str) -> None:
    values = {k: str(args[k]).strip()[:1000] for k in FIELDS if args.get(k)}
    if values.get("category") not in CATEGORIES:
        values.pop("category", None)
    for field, share in (("address", 0.6), ("preferred_time", 0.5), ("details", 0.4)):
        if field in values and not came_from_customer(values[field], customer_text, share):
            del values[field]
    with ai_tx(request_id) as conn:
        # Once staff have quoted, the job they priced must not change under them.
        conn.execute(
            """update requests set category = coalesce(%(category)s, category),
                      address = coalesce(%(address)s, address), details = coalesce(%(details)s, details),
                      preferred_time = coalesce(%(preferred_time)s, preferred_time)
               where id = %(id)s and status = 'requested'""",
            {**dict.fromkeys(FIELDS), **values, "id": request_id})


def is_danger(args: dict) -> bool:
    return args.get("is_emergency") in (True, "true", "True")


def escalate(conn, request_id: int, args: dict) -> None:
    """Runs in the transaction that also tells the customer, so that neither can happen without the other."""
    become_ai(conn, request_id)
    conn.execute("update requests set human_takeover = true, is_emergency = is_emergency or %s where id = %s",
                 (is_danger(args), request_id))
    note(conn, request_id, str(args.get("reason") or "No reason given")[:1000])
    conn.execute("reset role")


def note(conn, request_id: int, words: str) -> None:
    """Only staff see this."""
    conn.execute("insert into messages (request_id, sender, body, held_reason) values (%s, 'ai', %s, 'handover note')",
                 (request_id, words))
