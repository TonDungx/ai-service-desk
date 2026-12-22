"""Web chat. The customer is whoever holds the cookie, and reads replies by polling."""
import re


def verify(cookie: str | None) -> bool:
    return bool(re.fullmatch(r"[\w-]{43}", cookie or ""))


def send(to: str, body: str, template: str | None = None) -> None:
    pass  # already visible: the chat page reads the messages table
