"""Twilio SMS."""
import base64
import hashlib
import hmac
from urllib.parse import parse_qsl

import httpx

from ..settings import env
from .base import Incoming, SendError


def verify(url: str, raw_body: bytes, signature: str | None) -> bool:
    """X-Twilio-Signature: HMAC-SHA1 of the public URL followed by every field, sorted by name."""
    token = env("TWILIO_AUTH_TOKEN")
    if not token or not signature:
        return False
    fields = sorted(parse_qsl(raw_body.decode("utf-8", "replace"), keep_blank_values=True))
    signed = url + "".join(k + v for k, v in fields)
    expected = base64.b64encode(hmac.new(token.encode(), signed.encode(), hashlib.sha1).digest())
    return hmac.compare_digest(expected, signature.encode("utf-8", "replace"))


def parse(raw_body: bytes) -> list[Incoming]:
    f = dict(parse_qsl(raw_body.decode("utf-8", "replace"), keep_blank_values=True))
    body = f.get("Body", "").strip()
    if f.get("NumMedia", "0") != "0":
        body = f"[image] {body}".strip()
    return [Incoming(f["From"], f["MessageSid"], body or "[empty message]")]


def send(to: str, body: str, template: str | None = None) -> None:
    sid = env("TWILIO_ACCOUNT_SID")
    try:
        r = httpx.post(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                       auth=(sid, env("TWILIO_AUTH_TOKEN")), timeout=10,
                       data={"To": to, "From": env("TWILIO_FROM"), "Body": body})
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise SendError(f"Twilio: {e}") from e
