"""The AI's three tools. None of them can confirm or price anything, and none takes a request id."""
import re

from ..db import ai_tx
from ..text import plain

CATEGORIES = ["plumbing", "electrical", "heating_cooling", "appliance", "carpentry", "painting", "cleaning", "other"]


def _tool(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required}}}


TOOLS = [
    _tool("save_details", "Save what the customer has told you so far. Call it whenever they give new information.", {
        "category": {"type": "string", "enum": CATEGORIES},
        "address": {"type": "string", "description": "Exactly as the customer wrote it. Leave out if not given."},
        "details": {"type": "string", "description": "The problem and the preferred time, in the customer's language."},
    }, []),
    _tool("ask_customer", "Send the customer one short message or question.", {
        "question": {"type": "string"},
    }, ["question"]),
    _tool("escalate", "Hand the chat to a person: danger, complaints, or questions about price, booking or status.", {
        "reason": {"type": "string"},
        "is_emergency": {"type": "boolean"},
    }, ["reason", "is_emergency"]),
]


def came_from_customer(address: str, customer_text: str) -> bool:
    """Small models invent addresses. Every number and most words must be in what the customer wrote."""
    said = set(re.findall(r"\w+", plain(customer_text)))
    words = re.findall(r"\w+", plain(address))
    return (bool(words) and all(w in said for w in words if any(c.isdigit() for c in w))
            and sum(w in said for w in words) >= len(words) * 0.6)


def save_details(request_id: int, args: dict, customer_text: str) -> str:
    values = {k: str(args[k]).strip()[:1000] for k in ("category", "address", "details") if args.get(k)}
    notes = []
    if values.get("category") not in CATEGORIES:
        values.pop("category", None)
    if "address" in values and not came_from_customer(values["address"], customer_text):
        del values["address"]
        notes.append("Address not saved: the customer has not given it. Ask for it.")
    if values:
        with ai_tx(request_id) as conn:
            row = conn.execute(
                """update requests set category = coalesce(%(category)s, category),
                          address = coalesce(%(address)s, address), details = coalesce(%(details)s, details)
                   where id = %(id)s and status = 'requested' returning id""",
                {"category": None, "address": None, "details": None, **values, "id": request_id}).fetchone()
        notes.insert(0, f"Saved: {', '.join(values)}." if row else
                     "Not saved: staff are already working on this request. Use escalate for changes.")
    return " ".join(notes) or "Nothing to save."


def escalate(request_id: int, args: dict) -> None:
    with ai_tx(request_id) as conn:
        conn.execute("update requests set human_takeover = true, is_emergency = is_emergency or %s where id = %s",
                     (args.get("is_emergency") in (True, "true", "True"), request_id))
        conn.execute("insert into messages (request_id, sender, body, held_reason) values (%s, 'ai', %s, 'handover note')",
                     (request_id, str(args.get("reason") or "No reason given")[:1000]))
