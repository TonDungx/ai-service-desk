"""Language, emergencies, and the fixed texts the system (never the AI) sends."""
import re
import unicodedata


def clean(value):
    """Drop what a database or a screen cannot hold: control characters and halves of a broken emoji."""
    if not isinstance(value, str):
        return value
    value = value.encode("utf-16", "surrogatepass").decode("utf-16", "replace")
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", value)


def is_blank(value: str) -> bool:
    """True when nothing would be visible: only spaces, control or zero-width characters."""
    return all(c.isspace() or unicodedata.category(c) in ("Cc", "Cf") for c in value)


def plain(text: str) -> str:
    """Lower case without Vietnamese accents: 'Chập điện' -> 'chap dien'."""
    text = unicodedata.normalize("NFD", text.lower().replace("đ", "d").replace("Đ", "d"))
    return "".join(c for c in text if not unicodedata.combining(c))


# --- Emergencies -----------------------------------------------------------------------------
# Most dangers are two words near each other, in either order: a thing (gas, wires, ceiling) and what is
# happening to it (leaks, sparks, falls). Listing whole phrases misses "gas bị rò" when it knows "rò gas".
#
# Accents matter: "cháy" is on fire, "chạy" runs, "chảy" drips, and typed without accents all three are
# "chay". So a word below is compared as: CHAY = written "cháy"; chay = typed without accents, meaning
# unknown, needs more context; chạy and chảy = neither.
_DANGER = set("cháy khói nổ sập ngập tràn vỡ đổ lửa giật rò xì hở mùi bể máu cứu đè bỏng ngất rơi khí phụt ầm gãy ngã té xỉu".split())
_UNSURE = {plain(w) for w in _DANGER}


def _word(w: str) -> str:
    p = plain(w)
    if w in _DANGER:
        return p.upper()
    return p + "_" if p in _UNSURE and p != w else p


def _words(text: str) -> str:
    """One space between words, ' . ' between sentences, nothing else."""
    text = unicodedata.normalize("NFC", text.lower()).replace("’", "'")
    text = re.sub(r"'s\b", " is", text).replace("'", "")
    return " ".join(["", *(_word(w) if w[0].isalnum() else "." for w in re.findall(r"[^\W_]+|[.;?!]+", text)), ""])


def _near(a: str, b: str, gap: int) -> str:
    """a and b in either order, at most `gap` words between, in one sentence."""
    between = rf"(?: \w+){{0,{gap}}} "
    return rf"(?:{a}){between}(?:{b})|(?:{b}){between}(?:{a})"


def _any(*rules: str) -> re.Pattern:
    return re.compile("|".join(rf"(?<= )(?:{r})(?= )" for r in rules))


# Checked first. The noise an alarm makes is an emergency; the alarm itself is not, and is removed below.
_ALARM = _any(
    _near(r"(?:smoke|fire|co|gas|monoxide) (?:alarm|detector)s?|(?:may|chuong|coi) bao \w+(?: co)?",
          r"going off|went off|goes off|ringing|scream\w*|blaring|sounding|keu|reo|hu|ru", 4),
    r"(?:carbon monoxide|co) (?:alarm|detector)(?: \w+){0,6} (?:wont stop|beep\w*|\d+)",
)
# Harmless uses of danger words. Removed before the rules run, so the rest of the message still counts.
_RUNS = re.compile(r"( (?:may|quat|nuoc|voi|dong ho|dieu hoa|tu lanh)(?: (?!boc |bi |phat )\w+){0,5} chay)(?= )")
_HARMLESS = _any(
    r"may giat|(?:may )?(?:hut|khu) (?:mui|khoi)(?: bep)?|(?:hut|khu) (?:MUI|KHOI)|ong (?:khoi|KHOI)(?! (?:bay|day))",
    r"(?:mau_? )?(?:xam|ghi) (?:khoi|KHOI)|mau_? (?:khoi|KHOI)|smoke gr[ae]y|hut(?: \w+){0,3} (?:khoi|KHOI)",
    # Figures of speech, and damage that is already history
    r"on fire with|explosion of colou?rs?|(?:sticker|culture|price|what a) shock|shock absorbers?|"
    r"shock(?:s|ed)?(?: (?!from|off|touch\w*|plug\w*|turn\w*|open\w*)\w+){0,5} (?:saw|see|seeing|read|heard|bills?|prices?|quotes?|costs?|expensive)(?!(?: \w+)* (?:touch|plug|switch))|"
    r"(?:CHAY|chay) tui|khuyen mai SAP|"
    r"(?:burst pipe|flood|smoke|fire) (?:damage|stains?)|am_? (?:khoi|KHOI)|stuck (?:choosing|deciding)|flood\w*(?: \w+){0,2} (?:back in|in \d{4}|last (?:year|month|summer|winter)|years ago)|"
    r"nam (?:ngoai|truoc|kia)(?: \w+){0,3} (?:NGAP|ngap)|truoc(?: day)? bi (?:NGAP|ngap)",
    r"(?:bao|chua|phong|chong|dap) (?:chay|CHAY|khoi|KHOI)|(?:chay|CHAY)(?: cai)? (?:noi|chao|xoong)",
    r"bong_?(?: den)?(?: \w+){0,3} (?:chay|CHAY)(?! (?:no|NO|lan))|(?:chay|CHAY) (?:bong_?|cau chi)|cau chi(?: \w+){0,2} (?:chay|CHAY)",
    r"thay (?:\w+ )?khoi go(?! (?:chay|boc|bay))|GIAT (?:minh|nuoc|cuc|tem|do)|rung GIAT",
    r"(?:noi|chao|xoong)(?: \w+)? (?:chay|CHAY)(?: \w+){0,2} day|(?:gia|danh|bat|len) (?:lua|LUA)",
    r"(?:khong|ko|k|chua|noi|nhin) (?:ro)(?! ri)|ro rang|(?:ri|gi) set|(?:SAP|sap) (?:nguon|mang|xep)|may tinh(?: bi)? SAP",
    r"khong (?:the )?(?:NO|no)(?: may)?|(?:khong|ko) (?:ro|RO) ri gi|bao (?:ro|RO) (?:ri )?(?:khi|KHI)(?: (?:gas|ga))?|(?:NO|no) may|(?:den|dien)(?: \w+)? chap chon|chap chon",
    r"(?:ga|gas) (?:giuong|goi|nem|trai giuong|lanh)|(?:drap|bo) ga|voi (?:phun|PHUN)|phun son",
    r"(?:smoke|fire|co|gas|carbon monoxide) (?:alarm|detector|sensor)s?",
    r"fire (?:door|place|surround|pit|extinguisher|escape|blanket|rated|proof|resistant|station|wood)s?|(?:wont|doesnt|not) fire",
    r"can ho|(?:giup|dong|hang) ho|khong(?: co| ra| len)? (?:lua|LUA)|den(?: \w+){0,3} lo mo|voi xit|spray (?:hose|head)|hose spray|"
    r"DO (?:be tong|mo hoi|rac|day|keo|dau|muc)|(?:not|isnt|no)(?: an?)? emergency|emergency (?:light|exit)s?|khong (?:phai )?khan cap",
    r"flood ?lights?|spark plugs?|ignit\w*(?: \w+){0,3} spark\w*|(?:wood|log) burning|burn(?:t|ed) out|ceasefire",
)

# "No gas smell, the pilot light just goes out" is about the light. The word gas stays, so that "no gas smell, the
# pipe is hissing" still counts. When anything in the message casts doubt, the denial is not believed at all.
_NO_SMELL = _any(
    r"(?:no|not an?|not any|isnt an?|isnt any)(?: \w+)? (?:gas smell|smell of gas)|(?:cant|cannot|dont|do not) smell (?:any )?gas",
    r"(?:khong|ko|k|hong)(?: he)? (?:co|nghe|thay|ngui|ngui thay|nghe thay|co thay)(?: co)? (?:mui|MUI) (?:gas|ga)",
)
_DOUBT = _any(r"but|though|although|however|yet|now|any ?more|any|again|think|maybe|not sure|says?|said|told|feel\w*|sick|ill|headaches?|sleepy|"
              r"\w*smell\w*|stink\w*|nhung|ma|con|nua|gio|hinh nhu|chac (?:la|vay|the|khong)|bao|noi|sao|khong biet|met|dau dau|choang|mui|MUI")

_GAS = r"gass?|gaz|ga|propane|butane|lpg|khi dot"
_ELECTRIC = (r"dien(?! (?:thoai|tu|nuoc|may|lanh))|o cam|o dien|day dien|cong tac|cau dao|aptomat|at to mat|phich cam|"
             r"binh nong(?: lanh)?|may nuoc nong")
_WIRING = r"wires?|wiring|cables?|sockets?|outlets?|plugs?|switch(?:es)?|panel|breakers?|fuse ?box|electric\w*"
_HOUSE = r"tran|tran_|tuong|mai|mai ton|la phong|thach cao|ban cong|xa go|san nha|san tang|nen nha|cau thang|be tong|dam nha|cua cuon|cot|kinh|gian giao|bang hieu"
_BUILDING = r"ceiling|roof|wall|scaffold\w*|beams|window pane|glass|sign|tree|balcony|beam|floor|stairs?|staircase|chimney|porch|plaster"
_PERSON = (r"mum|mom|mother|dad|father|son|daughter|baby|child|children|kids?|husband|wife|grand\w+|man|woman|"
           r"someone|somebody|person|people|he|she|i|we|they")
_NGUOI = r"nguoi|be|be_|con|chau|me|bo|ba|ong|chong|vo|vo_|dua|toi|minh|em|chi|anh"

_RULES = (
    # Gas
    _near(_GAS, r"mui|MUI|ngui|ro|RO|ro ri|ri|xi|XI|ho|HO|phun|xit|PHUT|phut (?:ra|manh)|thoat|nong nac|NO|khoan trung|"
                r"\w*smell\w*|lea?e?k\w*|odou?rs?|stink\w*|stench|reek\w*|hiss\w*|escap\w*|coming out|blowing|everywhere", 8),
    r"(?:trung|dut|thung|VO|vo|BE) (?:\w+ )?(?:ong|day) (?:dan )?(?:gas|ga)|(?:hit|cut|drilled|burst)(?: \w+){0,3} gas (?:pipe|line|main)",
    r"theres gas|there is gas|(?:co|nghe|thay) hoi (?:gas|ga)|left (?:the )?gas on|hiss\w*(?: \w+){0,4} (?:cooker|stove|hob|oven|boiler|meter)|(?:cooker|stove|hob|oven|boiler|meter)(?: \w+){0,3} hiss\w*|rotten eggs?|trung thoi|fumes|(?:KHI|khi) (?:\w+ )?(?:PHUT|phut ra|xit|xi|XI)",
    # Fire and smoke
    r"CHAY|KHOI|khet|hoa hoan|boc (?:khoi|chay|lua|KHOI|LUA)|chay nha|chay (?:den thui|rui|lan)",
    r"(?:boc|bung|tia|toe|xet|net|nhay|phut|PHUT|co|ra|lan|thay) (?:lua|LUA)(?! (?:yeu|nho yeu|vang|xanh))|(?:lua|LUA) (?:lan|boc|bung|chay|CHAY|lon|ra|ngun)",
    r"(?:co|nhieu|day|thay|toan|mu|xi) khoi(?! dong)|khoi (?:dang )?(?:boc|den|day|nghi|bay|mu|trang|chui|tuon|toa)",
    # "nha toi dang chay" is a house on fire, "nuoc nha toi chay yeu" and "may lanh dang chay" are not.
    r"(?:nha|bep|phong|can ho|kho|rem|o cam|o dien|day dien|cau dao|tu dien)"
    r"(?: (?:toi|minh|em|anh|chi|ban|bep|tro|ngu|khach|tam|hang xom|thi|dang|bi|bat dau|sap|la|cung|lai|no)){0,4} chay"
    r"(?! (?:nuoc|may|quat|dien|duoc|on|yeu|cham|khong|ko|lai|bang|thu|tot|em|ngon|deu|manh|binh))",
    r"bi chay(?! (?:nuoc|mau|cham|yeu|khong|ko))|(?<=\. )(?:dang )?chay (?:roi|o|lon)|(?<=^ )(?:dang )?chay (?:roi|o|lon)",
    r"fires?|flames|smoke|smoking|ablaze|explo\w+|bl(?:ew|own) up|(?:is|are|was|something|smells?|smelled) (?:\w+ )?burning|burning",
    _near(r"burnt|burned|scorch\w*|charred|melt\w*|singed", rf"\w*smell\w*|plastic|rubber|{_WIRING}", 4),
    r"phat no|(?:NO)|(?:dien|gas|ga|cam) no(?= (?:lach|cai|tung|bum|roi|to|lam|dung))|den no(?= (?:lach|tung|bum))|no (?:binh|lach tach|cai dung|tung|bum)",
    # Electricity
    _near(_ELECTRIC, r"chap|giat|GIAT|xet|toe|ho|HO|dut|NO", 3),
    rf"(?:{_ELECTRIC})(?: bi)? (?:ro|RO)|(?:ro|RO)(?: ri)? dien|cham (?:dien|mach|chap)|doan mach|te_? (?:tay|nguoi)",
    r"(?:bi )?chap (?:mach|chay)|giat (?:te|nga|ban|minh)|bi GIAT",
    r"(?:nuoc|dot|ngam|chay)(?: \w+){0,4} (?:vao|vo|qua|trong|xuong|toi|den|len)(?: \w+)? (?:o dien|o cam|tu dien|cau dao|den tran_?|bang dien)",
    r"(?:o dien|o cam|tu dien)(?: \w+){0,2} (?:ngam|uot|ngap)",
    r"sparks?|sparking|sparked|short circuit\w*|electrocut\w*",
    # From any appliance, tap or switch. "Shock" at a bill was removed above.
    r"shocks?|shocked (?:by|when|from|off|me|us|him|her|my)|jolts?|zapp?(?:s|ed|ing)?|tingl\w*",
    _near(r"buzz\w*|(?:a|is|electric\w*|small|slight) current", r"touch\w*", 5),
    _near(r"GIAT", r"cham|dung|so|rua|cam|mo|tam|tay|nguoi|te_|tu lanh|may giat_|lo vi song|lo nuong|bep|voi|am|noi com|may|vo_", 5),
    r"bi giat|(?:cham|dung|so|rua|mo)(?: \w+){0,5} (?:la|thi|lai|thay) giat|te_ te_|te te|te_ (?:ran|ca|cong|lien)|"
    r"nhiem dien|(?:vo_?|voi nuoc|voi sen)(?: \w+){0,3} co dien",
    _near(_WIRING, r"bare|exposed|burning|crackl\w*|buzz\w*|arcing", 4),
    _near(r"wires?|cables?|sockets?|outlets?|plugs?|switch|panel|breakers?|fuse ?box", r"(?<!not )(?<!as )hot(?! (?:water|taps?|plate|tub))", 4),
    _near(r"lights?", r"buzz\w*|crackl\w*|popping", 3), r"(?:is|are|still) live(?! (?:in|at|on|near))|thrown (?:back|across)",
    r"live (?:wires?|wiring|cables?)|(?:wires?|wiring|cables?|theyre)(?: \w+){0,2} live|arc(?:s|ed|ing)",
    r"(?:water|leak\w*|drip\w*)(?: \w+){0,4} (?:on|onto|into|over|through|in|inside|from|near|of)(?: \w+){0,2} "
    r"(?:sockets?|outlets?|fuse ?box|breakers?|electrics|lights?|power strip|extension lead)|(?:socket|outlet|fuse ?box) (?:is|got) wet",
    # Water
    r"ngap(?! ngung)|NGAP|flood\w*|carbon monoxide|(?:lenh|linh|lai) lang|sewage|lut (?:nha|het)",
    _near(r"nuoc", r"TRAN|tran (?:vo|vao|ra|khap|len|het)|phun|PHUN|PHUT|phut (?:ra|len|cao)|chay_? (?:ra|xuong)(?: \w+)? (?:cau thang|hanh lang)|xoi|ao ao|AM AM|tum lum|trao|khap nha|khong khoa duoc|khoa khong duoc|dang (?:len|cao)|tuon|phot|xit|"
          r"rao rao|nhu (?:suoi|thac)", 4),
    _near(r"ong", r"VO|bi vo|BE|bi be|NO", 4), r"(?:vo|be) (?:duong )?ong|ong(?: nuoc)? (?:vo|be) (?:roi|tung)",
    _near(r"water|pipes?|mains?|hose|tank|boiler", r"pour\w*|gush\w*|burst\w*|spray\w*|shoot\w*|everywhere|ankle|knee|rising|"
          r"rushing|overflow\w*|all over|com(?:e|es|ing) (?:up|through|thru|in|down)|running (?:into|down|through)|snapped|"
          r"(?:came|blew|sheared|snapped) off|cant (?:turn|shut|stop)(?: \w+)? off|wont stop(?! dripping)", 5),
    r"fill\w* up|(?:inch|inches|feet|foot|cm) of water|up to (?:my|our|the) (?:ankles?|knees?|waist)|water (?:line|main|pipe)(?: \w+)? (?:broke|gone|cracked)|steam(?: \w+){0,3} (?:shoot|pour|hiss)\w*",
    # The building
    _near(_HOUSE, r"SAP|sap (?:do|den noi|roi|xuong)|roi (?:xuong|trung|tung)|rot|sut|lun|nghieng|lac lu|sap_? bay|nut(?: \w+){0,2} (?:rong|toac)|sup|vong|rang rac|toac|phong_? len|bay mat|"
                  r"GAY|gay(?! (?:tieng|on|ra|mui|kho|mat))", 8) + r"|mai ton(?: \w+){0,5} (?:lat|bay)",
    rf"(?:{_HOUSE})(?: \w+){{0,4}} (?:DO|ROI)|tuong(?: \w+){{0,4}} do (?:sang|len|xuong|vao)|treo bang(?: \w+)? day dien|sup (?:xuong|do)|(?:do|DO) sup|sat lo",
    r"SAP|(?:bi|dang|muon|gan) sap|sap (?:tung|mot)|sap_? (?:ROI|DO|roi xuong)|(?:gach|ngoi|be tong|kinh)(?: \w+)? (?:ROI|roi|rot) (?:xuong|trung)|sap (?:do|sap)|do sap|sap (?:tran|nha|mai|tuong|xuong)|collaps\w*|cav(?:ed|ing|es) in",
    rf"(?:{_BUILDING})(?: (?!tiles?|shelf|shelves|paint|paper|lights?|lamp|clock|units?|cabinet|mirror|picture)\w+){{0,7}} "
    r"(?:falling|fell|fall|com(?:ing|es) down|came down|sagging|bulging|bowing|leaning|cracking|tilting|tipping|swinging|dropped|pulling away|com(?:e|ing) away|came (?:away|through)|hanging by|breaking away|giving way|gave way|crumbling)",
    r"fall(?:ing|en)?(?: down)? (?:from|off|through) (?:the |my |our )?(?:ceiling|roof)|beams? (?:\w+ ){0,2}(?:creak|groan)\w*|crack(?: \w+){0,5} (?:opened|opening|widening|wider)",
    # People
    r"trapped|had a (?:\w+ )?fall|moaning|chest (?:feels? |is )?(?:tight|pains?|hurts)|injur\w*|bleed\w*|unconscious|passed out|faint(?:ed|ing)|dizzy|(?:cant|cannot|hard to|trouble) breath\w*",
    rf"(?:{_PERSON}|hes|shes|theyre|were|im) (?:(?:is|are|am|got|gets|been) )?stuck(?! (?:a|the|it|this|on|with|between choices)\b)|"
    r"emergency|khan cap|nguy hiem|unresponsive|not breathing|(?:call|called) (?:911|999|112|113|114|115)|"
    r"(?:cut|burnt|burned|broke|hurt) (?:my|his|her) (?!pan|pot|toast|phone|lamp|chair)\w+|locked (?:himself|herself|themselves)",
    _near(r"lifts?|elevators?", r"stuck|trapped|jammed|wont open", 8) + r"|(?:lift|elevator)(?: \w+){0,3} (?:stopped|dropped|fell)", _near(r"thang may", r"ket|ben trong|o trong|tut|ROI|dung (?:giua|im)|kep", 9),
    r"(?<!nghien )(?:cuu|CUU)|bi thuong|MAU|(?:chay|chay_|nhieu) mau(?! (?:trang|xanh|vang|do_?|den|xam|son))|mau (?:chay|ra)|NGAT|ngat xiu|"
    r"bat tinh|kho tho|chong mat|ngo doc|nhuc dau|buon non|XIU|(?:bi|vua) xiu|throwing up|feel(?:ing)? sick|nause\w*|ket (?:tay|chan|dau|nguoi)|khong cu dong|bat dong|khong tho duoc|ngop|dut tay|bi kep|kep (?:tay|chan|dau)|(?:nga|te) (?:tu|xuong|trong|cau thang|gay)|(?:bi|te) nga|NGA(?! (?:tu|ba|nam|sau|bay)_?(?= ))|(?:bi )?BONG|bong (?:tay|chan|nang)|(?:goi|keu)(?: \w+){0,3} (?:khong|ko) (?:day|phan ung)",
    r"(?:DE|de) (?:len (?:\w+ )?(?:nguoi|chan|tay|dau|con|be_?)|ngang|trung|chan)|trung (?:dau|mat|nguoi|chan)",
    rf"(?:{_NGUOI})(?: \w+){{0,3}} (?:lo mo|TE(?! ra))",
    rf"(?:{_PERSON}|\w*dad|\w*ma|\w*pa)(?: (?!in love)\w+){{0,2}} (?:fell|fallen)|(?:is|isnt|not|wont)(?: not)? (?:replying|responding|answering|moving|waking|wake)(?: (?:us|me|up))?|"
    rf"(?:{_PERSON}|toddler|is|got|are|been|hes|shes) locked in(?:side)?|(?:jammed|came off|locked|wont open)(?: \w+){{0,4}} inside|stopped (?:answering|responding|breathing|moving)|"
    r"(?:leg|arm|hand|foot|fingers?|head)s? (?:\w+ )?(?:is |are |got )?(?:burnt|burned|crushed|pinned|caught|stuck|under)|"
    r"(?:fell|came down|dropped|landed|tipped|toppled)(?: over)? (?:on|onto|on top of) (?:\w+ ){0,3}(?:leg|arm|hand|foot|fingers?|head|back|him|her|me|mum|mom|dad|son|daughter|baby|child|kid|wife|husband)",
    rf"(?:{_NGUOI})(?: \w+){{0,2}} ket (?:cung |lai )?(?:o )?(?:trong|duoi)|ket(?: \w+){{0,8}} ben trong|tu khoa (?:trai )?(?:cua|minh)",
    r"bao khi co|KHI co|khi doc|dot than(?: \w+){0,3} (?:phong|nha)",
)
_EMERGENCY = _any(*_RULES)


def _without_harmless(words: str) -> str:
    believed = _NO_SMELL.sub("- gas", words)
    if not _DOUBT.search(believed):
        words = believed
    return _HARMLESS.sub("-", _RUNS.sub(r"\1_", words))


def is_emergency(text: str) -> bool:
    words = _words(text)
    return bool(_ALARM.search(words) or _EMERGENCY.search(_without_harmless(words)))


# --- Language --------------------------------------------------------------------------------
# Common words that exist in only one of the two languages, for Vietnamese typed without accents.
_VI_WORDS = set("""khong ko nha nuoc duoc dien anh chi hong sua giup duong quan toi mui bi bep phong tho ngap chay khoi
binh giat lanh nong cua cho minh ben voi bon cau trong nghe thay ra vao roi nhe oi cam mai chieu gio ngay thu tuan dia
gap qua lam cai con chau gi sao va la muon can them hoi sang chu nhat""".split())
_EN_WORDS = set("""the my is are i im it its at of and with you your we our need please not was were has have what when where
how this that there here from for am pm hi hello thanks thank street road near a in on to be will would could wont dont
cant smell leaks leaking broken kitchen house home water door""".split())


def language(text: str) -> str:
    words = re.findall(r"[^\W\d_]+", unicodedata.normalize("NFC", text.lower()).replace("’", "").replace("'", ""))
    accented = sum(plain(w) != w for w in words)
    vi, en = accented + sum(w in _VI_WORDS for w in words), sum(w in _EN_WORDS for w in words)
    return "vi" if vi > en or (accented and vi == en) else "en"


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
    "photo_dropped": {
        "en": "Your message arrived, but the photo was not saved because you have sent a lot today. "
              "Please describe what it shows.",
        "vi": "Chúng tôi đã nhận được tin nhắn, nhưng không lưu được ảnh vì hôm nay bạn đã gửi quá nhiều. "
              "Bạn hãy mô tả nội dung ảnh nhé.",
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
