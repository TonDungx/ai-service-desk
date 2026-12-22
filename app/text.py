"""Language, emergencies, and the fixed texts the system (never the AI) sends."""
import re
import unicodedata


def plain(text: str) -> str:
    """Lower case without Vietnamese accents: 'Chập điện' -> 'chap dien'."""
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d").replace("Đ", "d"))
    return "".join(c for c in text if not unicodedata.combining(c))


# Matched with accents, because without them they mean something harmless too
# ("máy lạnh không chạy" = the AC does not run; "cháy" = on fire).
_ACCENTED = re.compile(r"\b(cháy|khói|ngập|nổ|sập)\b")
_PLAIN = re.compile(
    r"\b("
    r"(mui|ro|ro ri|xi|hoi) (khi )?(gas|ga)|"
    r"chap (dien|mach|chay)|dien giat|giat dien|ro dien|toe lua|tia lua|boc khoi|boc chay|"
    r"chay nha|hoa hoan|khet|ngap nuoc|ngap nha|nuoc ngap|"
    r"smell(s|ing|ed)? (\w+ ){0,3}gas|gas (leak\w*|smell\w*|odou?r)|leak\w* gas|"
    r"smell\w* (\w+ ){0,3}(burning|smoke)|burning smell|"
    r"fire|flames?|smoke|smoking|spark(s|ing|ed)?|short circuit\w*|electrocut\w*|"
    r"collaps\w*|trapped|injured|bleeding|cuu (voi|toi)|bi thuong|"
    r"electric(al)? shock\w*|flood(s|ed|ing)?|carbon monoxide"
    r")\b"
)


def is_emergency(text: str) -> bool:
    return bool(_ACCENTED.search(unicodedata.normalize("NFC", text.lower())) or _PLAIN.search(plain(text)))


_VI_WORDS = {"toi", "nha", "nuoc", "khong", "duoc", "dien", "anh", "chi", "hong", "sua", "giup", "duong", "quan"}


def language(text: str) -> str:
    accented = re.search(r"[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]",
                         unicodedata.normalize("NFC", text.lower()))
    return "vi" if accented or len(_VI_WORDS & set(plain(text).split())) >= 2 else "en"


NOTICES = {
    "emergency": {
        "en": "This sounds urgent. If anyone is in danger, leave the building and call your local emergency "
              "number now. A person on our team has been alerted and will take over this chat.",
        "vi": "Tình huống này có vẻ khẩn cấp. Nếu có nguy hiểm, hãy ra khỏi nhà và gọi ngay số khẩn cấp "
              "(114 cứu hoả, 115 cấp cứu). Nhân viên của chúng tôi đã được báo và sẽ tiếp nhận cuộc chat này.",
    },
    "handoff": {
        "en": "Thanks. I'm passing this to a person on our team, who will reply here.",
        "vi": "Cảm ơn bạn. Tôi đang chuyển cuộc chat này cho nhân viên, họ sẽ trả lời bạn tại đây.",
    },
    "ai_down": {
        "en": "Our assistant is not available right now, so a person on our team will reply here.",
        "vi": "Trợ lý tự động hiện không hoạt động, nên nhân viên của chúng tôi sẽ trả lời bạn tại đây.",
    },
    "limit": {
        "en": "You have reached today's limit for the automatic assistant. A person on our team will reply here.",
        "vi": "Bạn đã dùng hết lượt trò chuyện với trợ lý tự động hôm nay. Nhân viên sẽ trả lời bạn tại đây.",
    },
}

# Outbox templates. booking_confirmed is queued only by the database trigger.
TEMPLATES = {
    "booking_confirmed": {
        "en": "Your booking is confirmed. {contractor} will handle the job at {address}.",
        "vi": "Lịch sửa chữa của bạn đã được xác nhận. {contractor} sẽ phụ trách công việc tại {address}.",
    },
    "quote_sent": {
        "en": "Our quote for this job is ${quote}. Reply here to accept it or ask a question. "
              "This is not a booking yet.",
        "vi": "Báo giá cho công việc này là ${quote}. Bạn hãy trả lời tại đây để đồng ý hoặc hỏi thêm. "
              "Đây chưa phải là xác nhận lịch sửa.",
    },
    "cancelled": {
        "en": "This request has been cancelled. Send a new message any time to start another one.",
        "vi": "Yêu cầu này đã được huỷ. Bạn có thể nhắn tin mới bất cứ lúc nào để tạo yêu cầu khác.",
    },
}


def render(template: str, lang: str, request: dict) -> str:
    fallback = {"en": "your address", "vi": "địa chỉ của bạn"}[lang]
    return TEMPLATES[template][lang].format(
        contractor=request["contractor"],
        address=request["address"] or fallback,
        quote=f"{(request['quote_cents'] or 0) / 100:,.2f}",
    )
