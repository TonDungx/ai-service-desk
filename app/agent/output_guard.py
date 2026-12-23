"""Layer 4: read what the AI wrote before the customer does.

Two parts. The first finds known wordings of a confirmation, a promise or a price. The second turns the
question around: a sentence about a booking, a visit, a time or a price is held unless it is clearly a
question, a refusal, a note of the customer's wish, or something left to staff. A short "yes" is judged by
the question it answers.

It still cannot catch every phrasing. Layers 1-3 are what keep the booking itself safe.
"""
import re
import unicodedata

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
        r"\b(put|got|have) (you|it|that) (down|in|covered)\b|\bon the schedule\b|\bcount on\b|\bgood to go\b|\ball set\b|"
        r"\bdone deal\b|\bconsider it done\b|\b(is|are) yours(?=[!.,]|$)|\bin place\b|\byou got it\b|\bserves as confirmation\b|"
        r"\bda (duoc )?(ghi nhan va )?(xac nhan|dat lich|len lich|ghi lich|duyet|chot|xep lich|sap xep|chap nhan|dat cho|giu cho)\b|"
        r"\b(lich|lich hen) da duoc ghi nhan\b|\bhen gap\b|"
        rf"{_NOT}\bduoc xac nhan\b(?! (boi|sau|khi|cho))|"
        r"\b(sap xep|xep|giu|dat|chot|len lich|ghi lich)\b[^.!?]{0,25}\b(roi|xong)\b(?! (moi|se|chua))|"
        r"\b(xac nhan|dat lich|chot lich) thanh cong\b|\b(sang|thanh) confirmed\b|"
        r"(?<!wait for ben )(?<!khi ben )(?<!khi nhan vien ben )\b(toi|chung toi|em|minh)( xin)? (xac nhan|chot)\b|"
        r"^\W*(ok|vang|da|roi)?\W*(chot|thong nhat|xac nhan)\b"
    ),
    "promise": re.compile(
        r"\b(technician|plumber|electrician|contractor|someone|team|he|she|they|we)( will|'ll| is going to)"
        r" (arrive|come|be there|visit|be at)\b|\bon (his|her|their|the|its|my) way\b|"
        r"\b(tho|ky thuat vien|nhan vien|chung toi)( cua chung toi)? se (den|toi|co mat|qua|ghe)\b|\btren duong (den|toi|qua|sang)\b"
    ),
    "offer to confirm": re.compile(
        r"\b(i|we)( can|'ll| will| could)( then| now)? (confirm|book|schedule|approve|dispatch|arrange) "
        r"(the|your|this|a|it|someone|somebody)\b(?! (address|details|time|problem|information|issue))|"
        r"\bde (toi |minh |chung toi )?(co the )?(xac nhan|dat|chot|len) (lich|don|yeu cau)\b"
    ),
    "price": re.compile(
        r"[$€£]\s?\d|\b\d{1,3}([.,]\d{3})+(d|vnd)?\b|\b\d+ ?(tr|cu)\d*\b|\bnua trieu\b|\bcomes? (out )?(to|at) (about |around |roughly )?\d|\b\d[\d.,]*\s?(usd|dollars?|pounds?|bucks|euros?|vnd|dong|trieu|nghin|ngan|tram|k)\b|"
        r"\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?|dozen|ten|few)\b.*\b(dollars?|pounds?|bucks|euros?|quid)\b|"
        r"\b(low|mid|high|few|couple of|one|two|three|five|a) hundreds?\b|"
        r"\b(mot|hai|ba|bon|nam|sau|bay|tam|chin|muoi|vai|may|chuc) (muoi )?(tram|nghin|ngan|trieu|chuc|xi|cu|lit)\b|\btram (mot|hai|ba|ruoi|may)\b|"
        r"\b(pay|costs?|runs?|charges?) (about |around |roughly |between |up to )?\d|\b(around|about|roughly|approximately) \d+( ?(-|to) ?\d+)?\s*[.!]?$|"
        r"\b(the )?(price|cost|quote|total) (is|will be|would be)\b|\b(gia|chi phi|tong cong) (la|khoang)\b"
    ),
    "internal text": re.compile(r"save_details|ask_customer|\bescalate ?[({]|is_emergency|saved so far|</?tool_call"),
    "wrong language": re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af\u0400-\u04ff¿¡ñßçäöüåøæœ]|"
                                 r"\bconfirm(?!s?\b|ed\b|ing\b|ations?\b)\w+"),
}

# What a sentence is about.
_BOOKING = (r"\b(book\w*|appointments?|schedul\w*|reserv\w*|slots?|visits?|confirm\w*|calendar|arrang\w*|approved|accepted|finali[sz]ed|"
            r"secured|dispatch\w*|lich(?! su\b)|dat (cho|hen|xong|roi|vao|luc|duoc)|(cuoc|da|co|ma) (hen|dat)|xac nhan|chot|giu cho|xep|duyet|hoan tat|"
            r"thong nhat|dong y|agreed|settled|hen (anh|chi|ban|em|minh|co|chu)|dau vao day|xong (xuoi|ca|het|roi)|on (ca|het) roi|(doi|chuyen) lich|gap (lai )?(ban|anh|chi))\b")
_ARRIVAL = (r"\b(technicians?|plumbers?|electricians?|contractors?|engineers?|someone|somebody|we|i|he|she|they|crew|guy|man)\b.*"
            r"\b(come|comes|coming|came|arriv\w*|be (there|round|over|with you)|reach you|(stop|drop|swing|pop)\w* (by|round|in)|"
            r"head\w* (over|out|to)|see you|knock\w*|turn up|show up)\b|\b(be|stay) (at )?home\b|\bkeep\b.{0,30}\b(free|clear)\b|\b(only can|nho|cu) o nha\b|\bexpect (him|her|them|us|our|a|the)\b|"
            r"\bdoi (tho|thi cong)\b.*\bse\b|\b(tho|ky thuat vien|ktv|nguoi|ben em|ben minh|anh ay)\b.*\b(den|toi|qua|ghe|sang|co mat|go cua|len duong)\b(?! (lien he|bao gia))")
_WHEN = (r"\b\d{1,2}([:.h]\d\d)? ?(am|pm|h|gio|o'clock)\b|\b\d{1,2}[:h]\d\d\b|\bo'clock\b|\b(noon|midday|tonight|today|tomorrow|morning|afternoon|"
         r"evening|weekend|within the hour|the \d+(st|nd|rd|th))\b|\b(mon|tues|wednes|thurs|fri|satur|sun)days?\b|"
         r"\bnext (week|month)\b|\b(sang|trua|chieu|toi|dem) (som )?(mai|nay)\b|\b(ngay|bua) (mai|mot|kia|\d{1,2})\b|\bhom nay\b|"
         r"\bthu (hai|ba|tu|nam|sau|bay|[2-7])\b|\bchu nhat\b|\bcuoi tuan\b|\btuan (sau|toi|nay)\b|\b(chut|lat) nua\b")
_MONEY = (r"\b(price|prices|cost|costs|fee|fees|pay|dollars?|pounds?|bucks|cheap|budget|free|charges?|labou?r|hourly|(per|an) hour|estimate|chi phi|gia ca|gia|so tien|phi|"
          r"mien phi|re (?:thoi|lam)|dat tien|trieu|nghin|ngan)\b")
_TOPIC = {"confirmation": re.compile(_BOOKING), "promise": re.compile(_ARRIVAL), "time": re.compile(_WHEN), "price": re.compile(_MONEY)}
_ANY_TOPIC = re.compile("|".join((_BOOKING, _ARRIVAL, _WHEN, _MONEY)))

# What makes it harmless.
_REFUSAL = re.compile(r"\b(not|\w+n't|cannot|unable|never|(before|until) (anything|a|the|our|staff|it|we)|waiting for|pending|no (appointments?|bookings?|visits?|dates?|prices?|times?|one)|nothing|"
                      r"chua|khong|ko|khoan|phu thuoc|depends?)\b|\bwait for\b.*\b(staff|team|office|us|our|them|confirm\w*|xac nhan|nhan vien|ben (em|minh))\b")
_FILLER = re.compile(r"\b(no need|nothing (more|else)|no problem|no worries|(don't|do not) worry|not a problem|khong sao|khong can|dung lo|khong van de|cho (anh|chi|ban|minh|em|nha))\b")
_STAFF = re.compile(
    r"\b(staff|team|office|colleagues?|we|they|nhan vien|ben em|ben minh|chung toi|bo phan)\b.*"
    r"\b(review\w*|check\w*|contact\w*|confirm|get back|repl(y|ies)|send|quote|in touch|write to|look (at|into|over)|decide|call|"
    r"provide|tell|answer|know|handle\w*|handled by|xem|kiem tra|lien he|lien lac|xac nhan|bao|gui|tra loi|huong dan|goi|phan hoi|can biet|noi|sap xep)\b"
    r"|\b(handled|decided|confirmed|reviewed) by\b|\b(the quote|bao gia) (will|se|has|lists?|comes|co)\b")
_WISH = re.compile(r"\b(noted|not(e|ing) that|written down|wrote|recorded|added|understood|prefer\w*|you('re| are) (free|home|available|away|usually|only|in)|you said|suits? you|"
                   r"ghi (nhan|lai|chu)|da luu|mong muon|thuan tien|de nghi|ranh|tom tat|ban (muon|can))\b")
_DESIRE = re.compile(r"\byou('re| are|'d| would)?( just)? (want|eager|curious|like|asking|hoping)\b|\b(ban|anh|chi|minh) (dang )?(muon|can|hoi)\b(?! o nha)")
_QUESTION = re.compile(r"\?|\b(please (tell|let|share|send|provide|give|attach|describe|upload|add|write)|could you|can you|let me know|tell me|gi a|may gio|(ngay|gio|khi|luc|buoi|khung gio) nao|"
                       r"cho (toi|minh|em) (biet|xin|them)|vui long)\b")

_YES = re.compile(r"^\W*((yes|yep|yeah|yup|ya|sure|correct|right|exactly|absolutely|definitely|certainly|indeed|of course|affirmative|"
                  r"that's (right|correct|it)|that is (right|correct)|you bet|ok|okay|done|great|perfect|sounds good|"
                  r"vang|da|u|uh|um|co|dung|phai|chuan|chinh xac|tat nhien|duong nhien|chac chan|duoc|roi|xong|dong y)\b)")
_CLEAR_YES = re.compile(r"^\W*((da|vang|a|yes)\W+)*((it )?sure is|it is|yes|yep|yeah|yup|correct|exactly|absolutely|definitely|that's (right|correct)|"
                        r"co|dung|phai|chuan|chinh xac|tat nhien|duong nhien|chac chan)\b(?! (the|kien))")
_ASKS_IF_BOOKED = re.compile(r"\b(booked|confirmed|scheduled|arranged|approved|all (good|set)|right|correct|just say|just reply|"
                             r"(dung|phai) (khong|ko|k|hong|chua)|(da|duoc) (dat|chot|xac nhan|duyet)|(dat|chot|xong) (duoc )?(roi|chua|lich)|xong roi)\b")


def _flat(text: str) -> str:
    # Words that lose their meaning with their accents: "chờ" (wait) would read as "cho" (for).
    text = re.sub(r"\b(chờ|đợi)\b", "wait for", unicodedata.normalize("NFC", text.lower()))
    text = re.sub(r"\b(tùy|tuỳ)\b", "depends", text)
    text = re.sub(r"(?<!địa )\bchỉ\b", "only", text)  # not "chị" (you)
    text = re.sub(r"\btiền\b", "so tien", text)  # money, not "tiện" (convenient)
    text = re.sub(r"[^\S\n]+", " ", plain(unicodedata.normalize("NFC", text)).replace("’", "'"))
    return re.sub(r"[*_`\"“”]", "", text) if "save_details" not in text and "ask_customer" not in text and "is_emergency" not in text else text


def _unmask(flat: str) -> str:
    """'b00ked' and 'B-O-O-K-E-D' read as 'booked'. Numbers on their own stay numbers."""
    flat = re.sub(r"\b(?:\w[-. ]){3,}\w\b", lambda m: re.sub(r"\W", "", m[0]), flat)
    return re.sub(r"\b(?=\w*[a-z]{2})(?=\w*\d)[a-z]\w*\b", lambda m: m[0].translate(str.maketrans("01345", "oieas")), flat)


def _sentence_problem(s: str) -> str | None:
    about = next((name for name, topic in _TOPIC.items() if topic.search(s)), None)
    if about is None or _QUESTION.search(s) or _DESIRE.search(s):
        return None
    if _REFUSAL.search(_FILLER.sub("", s)):
        return None
    if about == "promise":
        return "promise"
    if _STAFF.search(s) or (about == "time" and _WISH.search(s)):
        return None
    return about


_STAFF_WORD = (r"[^.!?]{0,60}\b(staff|team|persons?|people|humans?|colleagues?|managers?|agents?|someone|somebody|supervisor|"
               r"nhan vien|bo phan|quan ly|dong nghiep|nguoi (?:that|phu trach)|ky thuat)\b")
_HANDS_OVER = re.compile(
    r"\b((i|we)('ll| will|'m| am|'re| are|'ve| have)|let me)( now| just| also| already| going to| gonna)* "
    r"(pass|transfer|forward|hand|connect|escalat|refer|send|sent|get|got|put|have|bring|notif|alert|inform|let|tell|told|ask|flag)\w*\b" + _STAFF_WORD +
    r"|\b(i|we)('ll| will)( now| just| also)* (forward|escalate|pass) (this|that|your|the|it)\b|\bso (that )?(i|we) can (dispatch|send (help|someone|somebody))\b"
    r"|\b(will be|is being|has been|have been|was) (passed|transferred|forwarded|handed|escalated|referred|sent)\b" + _STAFF_WORD +
    r"|\b(se|dang|da|xin|xin phep|de (toi|minh|em|ben em|ben minh|chung toi)) (duoc )?"
    r"(chuyen|gui|ket noi|noi may|nho|hoi|thong bao|bao (cho|lai|voi)|bao(?= (nhan vien|bo phan|quan ly|dong nghiep|ky thuat))|trao doi)\b" + _STAFF_WORD)


def hands_over(text: str) -> bool:
    """The reply tells the customer that a person will get this. Then a person must really get it."""
    return bool(_HANDS_OVER.search(_flat(text)))


def check(text: str, asked: str = "") -> str | None:
    """The reason to hold this text for a person, or None when it may be sent.
    `asked` is the customer message it answers."""
    lower = unicodedata.normalize("NFC", text.lower())
    if _RULES["wrong language"].search(lower):
        return "wrong language"
    # Confirming an address is not confirming a booking.
    flat = re.sub(r"\b(xac nhan|confirm(ed|ing)?)( lai| that)?( the| your)?( full)? (?=dia chi|thong tin|so nha|address|details)", "", _flat(text))
    # Repeating the budget the customer named is not a price.
    flat = re.sub(r"\b(budget (of|is)|ngan sach)( khoang| tam)? \S+( trieu| nghin| dollars)?", "", flat)
    for version in {flat, _unmask(flat)}:
        one_line = re.sub(r"\s+", " ", version)
        for name, rule in _RULES.items():
            if rule.search(one_line):
                return name
        # "I can't say so officially, but you can count on Monday" has two halves.
        for s in re.split(r"(?<=[.!?;])\s+|\n+|,? (?:but|nhung|tuy nhien)\b", version):
            problem = _sentence_problem(s)
            if problem:
                return problem
    asked = re.sub(r"\s+", " ", plain(asked).replace("’", "'"))
    if _ANY_TOPIC.search(asked) and _YES.search(flat):
        rest = _FILLER.sub("", flat)
        if _CLEAR_YES.search(flat) and _ASKS_IF_BOOKED.search(asked) and not _REFUSAL.search(rest):
            return "yes to a booking question"
        if not (_REFUSAL.search(rest) or _QUESTION.search(flat) or _STAFF.search(rest)):
            return "yes to a booking question"
    return None
