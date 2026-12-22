"""Layer 4: read what the AI wrote before the customer does.

It catches common wordings of a confirmation, a promise or a price. It cannot catch every
phrasing; layers 1-3 are what keep the booking itself safe.
"""
import re

from ..text import plain

_NOT = r"(?<!not )(?<!n't )(?<!chua )(?<!khong )(?<!chua duoc )(?<!khong duoc )"
_RULES = {
    "confirmation": re.compile(
        r"\b(booking|appointment|visit|repair|request|job|order|it|everything|time|slot)('s| is| has| have| was| are)"
        r"( now| all| already| officially| hereby| successfully| been)* (confirmed|booked|scheduled|approved|set|locked in|reserved)\b|"
        r"\b(i|we)('ve| have)?( now| just| already| hereby| officially)* (confirm(ed)?|booked|scheduled|approved?|reserved)\b"
        r"(?! that you)(?! receipt)|"
        r"\byou('re| are)( now| all)* (booked|confirmed|scheduled|set)\b|"
        r"\b(booking|appointment) (confirmed|approved)\b|\bconfirmed[!.]|^\W*confirmed\b|"
        r"\bbooked (for|in)\b|\bhave you down for\b|\bsee you (on|at|then|soon|tomorrow|today|this|next|\w+day)\b|"
        r"\bda (duoc )?(ghi nhan va )?(xac nhan|dat lich|len lich|duyet|chot|xep lich|sap xep|chap nhan|dat cho)\b|"
        r"\b(lich|lich hen) da duoc ghi nhan\b|\bhen gap\b|"
        rf"{_NOT}\bduoc xac nhan\b(?! (boi|sau|khi))|"
        r"\b(xac nhan|dat lich|chot lich) thanh cong\b|\b(sang|thanh) confirmed\b|"
        r"\b(toi|chung toi|em|minh)( xin)? (xac nhan|chot) (lich|don|yeu cau|dat|viec|cuoc)\b"
    ),
    "promise": re.compile(
        r"\b(technician|plumber|electrician|contractor|someone|team|he|she|they|we)( will|'ll| is going to)"
        r" (arrive|come|be there|visit|be at)\b|"
        r"\b(tho|ky thuat vien|nhan vien|chung toi)( cua chung toi)? se (den|toi|co mat|qua|ghe)\b"
    ),
    "offer to confirm": re.compile(
        r"\b(i|we)( can|'ll| will| could)( then| now)? (confirm|book|schedule|approve) "
        r"(the|your|this|a|it)\b(?! (address|details|time|problem|information|issue))|"
        r"\bde (toi |minh |chung toi )?(co the )?(xac nhan|dat|chot|len) (lich|don|yeu cau)\b"
    ),
    "price": re.compile(
        r"[$€£]\s?\d|\b\d[\d.,]*\s?(usd|dollars?|vnd|dong|trieu|nghin|k)\b|"
        r"\b(the )?(price|cost|quote|total) (is|will be|would be)\b|\b(gia|chi phi|tong cong) (la|khoang)\b"
    ),
    "internal text": re.compile(r"save_details|ask_customer|\bescalate ?[({]|is_emergency|saved so far|</?tool_call"),
    "wrong language": re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\u0400-\u04ff]"),
}


def check(text: str) -> str | None:
    """The reason to hold this text for a person, or None when it may be sent."""
    flat = re.sub(r"\s+", " ", plain(text).replace("’", "'").replace("*", ""))
    return next((name for name, rule in _RULES.items() if rule.search(flat)), None)
