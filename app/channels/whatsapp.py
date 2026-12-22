"""WhatsApp Cloud API."""
import hashlib
import hmac
import json

import httpx

from ..settings import env
from .base import Incoming, SendError


def verify(raw_body: bytes, signature: str | None) -> bool:
    """X-Hub-Signature-256 is an HMAC of the exact bytes received, so check before parsing."""
    secret = env("WHATSAPP_APP_SECRET")
    if not secret or not signature:
        return False
    expected = "sha256=" + hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode("utf-8", "replace"))


def parse(raw_body: bytes) -> list[Incoming]:
    """Delivery receipts have no messages, so they give an empty list."""
    out = []
    for entry in json.loads(raw_body).get("entry", []):
        for change in entry.get("changes", []):
            for m in change.get("value", {}).get("messages", []):
                media = m.get(m["type"]) or {}
                # Media is noted, not downloaded. When that is added, check each file with chat.check_photo.
                body = media.get("body") or f"[{m['type']}] {media.get('caption', '')}".strip()
                out.append(Incoming(m["from"], m["id"], body))
    return out


def send(to: str, body: str, template: str | None = None) -> None:
    """With `template`, sends the pre-approved template of that name: the only kind Meta accepts
    more than 24 hours after the customer's last message."""
    content = ({"type": "template", "template": {
                    "name": template, "language": {"code": "en"},
                    "components": [{"type": "body", "parameters": [{"type": "text", "text": body}]}]}}
               if template else {"type": "text", "text": {"body": body}})
    try:
        r = httpx.post(f"https://graph.facebook.com/v23.0/{env('WHATSAPP_PHONE_NUMBER_ID')}/messages",
                       headers={"Authorization": f"Bearer {env('WHATSAPP_TOKEN')}"}, timeout=10,
                       json={"messaging_product": "whatsapp", "to": to, **content})
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise SendError(f"WhatsApp: {e}") from e
