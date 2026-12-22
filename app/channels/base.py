"""What every channel provides: verify(...) the caller, parse(...) into Incoming, send(...) a reply."""
from dataclasses import dataclass


@dataclass
class Incoming:
    customer_ref: str
    provider_id: str
    body: str


class SendError(Exception):
    pass
