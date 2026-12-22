"""One signed-token helper, used for the staff cookie and the contractor link."""
import base64
import hashlib
import hmac
import json
import time

from .settings import DEV_SECRET, env


def _mac(data: str) -> str:
    key = env("SECRET_KEY", DEV_SECRET).encode()
    return hmac.new(key, data.encode(), hashlib.sha256).hexdigest()


def sign(kind: str, seconds: int, **claims) -> str:
    body = {**claims, "kind": kind, "exp": int(time.time()) + seconds}
    data = base64.urlsafe_b64encode(json.dumps(body).encode()).decode().rstrip("=")
    return f"{data}.{_mac(data)}"


def unsign(kind: str, token: str | None) -> dict | None:
    data, _, mac = (token or "").partition(".")
    if not hmac.compare_digest(mac.encode(), _mac(data).encode()):
        return None
    body = json.loads(base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)))
    return body if body["kind"] == kind and body["exp"] > time.time() else None


def first_chat(message_id: str) -> str:
    """The chat cookie for a browser that has none yet. Made from the random id of its first message, so when
    the answer is lost and the browser tries again, it gets the same chat back."""
    key = env("SECRET_KEY", DEV_SECRET).encode()
    return base64.urlsafe_b64encode(hmac.new(key, f"chat:{message_id}".encode(), hashlib.sha256).digest()).decode().rstrip("=")


def pseudonym(value: str) -> str:
    """Counts a visitor without storing their IP address."""
    return _mac(f"viewer:{value}")[:32]
