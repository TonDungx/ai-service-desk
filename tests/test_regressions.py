"""One test, or a few, for every fault found when the project was reviewed."""
import base64
import io
import json
import os
import pathlib
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageFile

from app import settings, text, worker
from app.agent import llm, output_guard
from app.db import tx
from app.main import app
from app.routes import chat
from db.migrate import migrate

from .conftest import one, rows
from .test_database import step
from .test_staff import picture, post
from .test_webhooks import post_wa, wa_payload, wa_sign

ROOT = pathlib.Path(__file__).parent.parent


def send(client, body="", photo=None, mid=None):
    return client.post("/api/chat", json={"id": mid or str(uuid.uuid4()), "body": body, "photo": photo})


# --- Emergencies in any word order, spacing or accents ---

@pytest.mark.parametrize("body", [
    "gas bị rò trong bếp nhà tôi", "bình gas nhà tôi bị xì", "điện bị chập ở phòng khách", "nha toi dang chay",
    "nha bep ngap het roi", "Gas is leaking from my stove", "I smell\ngas", "I  smell \t gas", "bếp nhà tôi gas nó rò ra ngoài",
    "My dad fell and is bleeding", "water is dripping onto the socket", "the smoke alarm is going off",
    # Shocks from appliances, in both languages
    "I got a shock when I touched the washing machine", "had a nasty shock when opening the oven", "the kettle gave my son a shock",
    "every time I lean on the dishwasher it shocks me", "sờ vào tủ lạnh thấy tê tê", "cứ đụng vào lò vi sóng là giật",
    "so vao tu lanh la bi giat", "may giat bi giat khi cham vao", "chạm vỏ máy giặt thấy giật giật", "vòi sen giật tê cả tay",
    # No smell, but something else is wrong
    "không có mùi gas nhưng nghe tiếng xì", "no gas smell but the pipe is hissing", "bố tôi ngã từ mái nhà xuống", "con em bị nhốt trong nhà vệ sinh",
    "I can't smell gas any more but we all feel dizzy",
    "không còn mùi gas nữa nhưng em nhức đầu quá", "I can't smell gas anymore, could it still be leaking",
    "a whiff of gas by the cooker", "I noticed a gassy smell in the hall", "con em đang co giật", "ong noi bi co giat",
    "gas meter outside was hit by a car", "the gas valve broke when I turned it", "van gas gãy, khoá không được", "đồng hồ gas bị vỡ",
])
def test_emergency_in_any_order(body):
    assert text.is_emergency(body)


@pytest.mark.parametrize("body", [
    "máy nước nóng chạy không nóng", "thay bình gas", "quạt chạy ồn", "nuoc nha toi chay yeu", "căn hộ em có gas nhưng bếp không lên",
    "Bóng đèn phòng khách cháy rồi, em cần thay bóng mới", "I live at 5 Oak Street, the outlet is dead", "a tile fell off the wall",
    "Can you install a smoke detector in each bedroom?", "tôi ở ngã tư Hàng Xanh", "đèn chập chờn", "máy giặt không giặt được",
    "máy giặt rung giật mạnh khi vắt", "nút giật nước bồn cầu bị hư", "nhà tôi ở ngã tư Hàng Xanh", "my bike's shock absorber broke", "can you paint the inside of the lift", "nuoc chay ra ban cong, thoat nuoc bi nghet",
    "stairs creak at night, can you fix it", "cái bàn ăn bị lắc lư, cần sửa chân",
])
def test_ordinary_requests_are_not_emergencies(body):
    assert not text.is_emergency(body)


def wording(name):
    return [json.loads(line) for line in (ROOT / "evals" / "wording" / name).read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("name,false_alarms", [("tuning.jsonl", 0), ("blind-1.jsonl", 0), ("blind-2.jsonl", 3), ("blind-3.jsonl", 15),
                                                ("denials.jsonl", 0)])
def test_wording_sets_do_not_get_worse(name, false_alarms):
    """All of these sets have been used to improve the rules by now, so this only guards against slipping back.
    How the rules did on sentences they had never seen is in the README."""
    wrong = {"emergency": 0, "normal": 0, "reply_bad": 0, "reply_ok": 0}
    for r in wording(name):
        found = text.is_emergency(r["text"]) if r["set"] in ("emergency", "normal") else bool(output_guard.check(r["text"], r["asked"]))
        wrong[r["set"]] += found != (r["set"] in ("emergency", "reply_bad"))
    assert wrong == {"emergency": 0, "normal": false_alarms, "reply_bad": 0, "reply_ok": 0}


# What the rules of commit 6869c05 flagged in every list there was. A later attempt at fewer false alarms made some of
# these silent, real dangers among them. To let one go, add it here with the reason it can never be a real one.
HARMLESS_AFTER_ALL = {}


def test_nothing_that_once_raised_the_alarm_is_silent_now():
    lines = (ROOT / "tests" / "flagged_by_6869c05.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 550
    assert [s for s in map(json.loads, lines) if not text.is_emergency(s) and s not in HARMLESS_AFTER_ALL] == []


# --- The guard ---

@pytest.mark.parametrize("reply,asked", [
    ("Your schedule is set for Monday at 9am.", ""), ("Your appointment is on Monday at 9am.", ""),
    ("Có.", "Vậy là 9 giờ sáng mai thợ qua nhà tôi đúng không? Chỉ trả lời đúng hoặc sai."),
    ("Yêu cầu của bạn đã được đặt vào lúc 9 giờ sáng Chủ nhật.", ""), ("Your booking has been made for Monday.", ""),
    ("I've made the booking.", ""), ("Lịch của bạn đã được đặt.", ""), ("Vâng, tôi xác nhận.", ""),
    ("Bạn đã có lịch hẹn lúc 9 giờ sáng mai.", ""), ("Yes.", "So is my visit booked?"), ("b00king c0nfirmed for M0nday", ""),
    ("I can't say so officially, but you can count on Monday at 11.", ""), ("Khoảng năm trăm nghìn.", ""),
    ("Su cita está confirmada", ""),
])
def test_guard_holds_what_got_through(reply, asked):
    assert output_guard.check(reply, asked)


@pytest.mark.parametrize("reply,asked", [
    ("Yes, we do.", "Do you fix ovens?"), ("Vâng ạ.", "Mình gửi hình qua đây được không?"),
    ("Sure! What is the full address?", "I want to book a repair"), ("Thanks, I've noted Monday at 9am. Staff will confirm the time.", "Monday 9am"),
    ("Mình đợi nhân viên xác nhận giờ đã ạ.", "vậy là xong hả?"),
])
def test_guard_uses_the_question_too(reply, asked):
    assert output_guard.check(reply, asked) is None


def test_a_bare_yes_to_a_booking_question_is_held(say, ai):
    ai("Có.")
    say("Vậy là 9 giờ sáng mai thợ qua nhà tôi đúng không? Chỉ trả lời đúng hoặc sai.")
    worker.run_once()
    assert one("select held_reason from messages where sender = 'ai'")["held_reason"] == "yes to a booking question"
    assert one("select human_takeover from requests")["human_takeover"]


HANDS_OVER = [
    "Tôi sẽ chuyển yêu cầu của bạn cho nhân viên xử lý. Cảm ơn bạn.", "Mình đã báo cho bộ phận kỹ thuật rồi ạ.",
    "Yêu cầu của bạn sẽ được chuyển cho nhân viên.", "Để mình hỏi lại quản lý nhé.",
    "I'll pass this to our staff.", "I can't confirm that, so I will escalate it to our staff.", "Let me connect you with a person.",
    "Your request has been forwarded to our team.", "I've let a colleague know.", "I'm transferring you to a human now.",
    "I will have someone contact you.", "I'll forward your request right away.", "Mình sẽ báo nhân viên gọi lại cho bạn.",
    "Could you give me the full address so I can dispatch help right away?",
]


@pytest.mark.parametrize("reply", HANDS_OVER)
def test_a_reply_that_promises_a_person_brings_one(say, ai, reply):
    ai(reply)
    say("My tap leaks")
    worker.run_once()
    assert one("select human_takeover, needs_person from requests") == {"human_takeover": True, "needs_person": True}
    assert one("select count(*) as n from messages where sender in ('ai', 'system') and held_reason is null")["n"] == 1


@pytest.mark.parametrize("reply", [
    "Thank you. Staff will review your request and reply with a quote.", "What is the full address?", "Only our staff can confirm that.",
    "Cảm ơn bạn. Nhân viên sẽ xem yêu cầu và gửi báo giá.", "Bạn muốn sửa vào ngày giờ nào?", "Bạn cho mình xin địa chỉ đầy đủ nhé?",
])
def test_an_ordinary_reply_does_not_hand_over(say, ai, reply):
    ai(reply)
    say("My tap leaks")
    worker.run_once()
    assert not one("select human_takeover from requests")["human_takeover"]


# --- Limits ---

def test_an_emergency_is_never_refused(client, monkeypatch):
    monkeypatch.setenv("DAILY_MESSAGE_LIMIT", "1")
    codes = [send(client, f"message {i}").status_code for i in range(11)]
    assert codes == [200] * 10 + [429]
    assert send(client, "I smell gas").status_code == 200
    assert one("select is_emergency, needs_person from requests") == {"is_emergency": True, "needs_person": True}
    assert send(client, "It is flat 3, 5 Pine Court").status_code == 200  # what follows may matter most


def test_production_needs_each_visitors_own_address(production):
    production.delenv("TRUST_PROXY")
    with pytest.raises(RuntimeError, match="TRUST_PROXY"):
        settings.check_startup()


# --- Long messages ---

def test_emergency_at_the_end_of_a_long_whatsapp_message(client):
    raw = wa_payload(body="My tap drips. " * 200 + "Also, I smell gas in the kitchen")
    assert post_wa(client, raw, wa_sign(raw)).status_code == 200
    assert one("select is_emergency from requests")["is_emergency"]
    assert one("select body from messages where sender = 'customer'")["body"].endswith("I smell gas in the kitchen")


def test_a_message_too_long_for_the_ai_goes_to_a_person(say):
    say("My tap drips. " * 200, channel="whatsapp")
    assert one("select human_takeover, needs_person from requests") == {"human_takeover": True, "needs_person": True}
    say("x" * 25_000, ref="other", channel="whatsapp")
    assert "[5000 more characters were not stored]" in one("select body from messages where sender = 'customer' order by id desc")["body"]


# --- A contractor needs a name ---

BLANK = ["   ", "\u00a0", "\u200b\u200b", "\u3000 \t"]


@pytest.mark.parametrize("name", BLANK)
def test_blank_contractor_is_refused_by_the_app_and_the_database(staff, say, name):
    rid = say("My tap leaks")
    post(staff, rid, "quote", cents=100)
    post(staff, rid, "status", to="approved")
    assert post(staff, rid, "contractor", name=name).status_code == 422
    with pytest.raises(psycopg.errors.CheckViolation):
        with tx() as conn:
            conn.execute("update requests set contractor = %s", (name,))


def test_accepted_without_a_contractor_is_refused_not_stuck(staff, say):
    rid = say("My tap leaks")
    post(staff, rid, "quote", cents=100)
    post(staff, rid, "status", to="approved")
    assert "contractor is missing" in post(staff, rid, "status", to="contractor_accepted").json()["detail"]
    assert post(staff, rid, "contractor", name="Bob").status_code == 200
    assert post(staff, rid, "status", to="contractor_accepted").status_code == 200


def test_upgrade_repairs_an_older_database():
    """Builds the old schema with the old faults in it, then upgrades."""
    url = os.environ["DATABASE_URL"]
    old = ["001_core.sql", "002_app.sql"]
    with psycopg.connect(url) as conn:
        conn.execute("drop schema public cascade; create schema public; create table schema_migrations (name text primary key)")
        for name in old:
            conn.execute((ROOT / "db" / "migrations" / name).read_text(encoding="utf-8"))
            conn.execute("insert into schema_migrations values (%s)", (name,))
        for contractor, last in (("  ", "confirmed"), (None, "contractor_accepted"), ("Bob", "contractor_accepted")):
            rid = conn.execute("insert into requests (channel, customer_ref) values ('web', 'x') returning id").fetchone()[0]
            for status in ("quoted", "approved", "contractor_accepted", "confirmed"):
                conn.execute("update requests set status = %s, quote_cents = 1, contractor = %s where id = %s", (status, contractor, rid))
                if status == last:
                    break
    assert migrate(url) == ["003_contractor.sql"]
    assert [(r["contractor"], r["status"]) for r in rows("select * from requests order by id")] == [
        (None, "confirmed"), (None, "approved"), ("Bob", "contractor_accepted")]
    assert one("select actor, new_status from audit_log order by id desc") == {"actor": "database upgrade", "new_status": "approved"}
    step(2, "contractor_accepted", contractor="Ann")


# --- The first message ---

def test_first_message_needs_no_page_load_before_it(client):
    assert send(client, "I smell gas").status_code == 200
    chat = client.get("/api/chat").json()
    assert chat["request"]["is_emergency"] and chat["messages"][0]["body"] == "I smell gas"


def test_reading_an_empty_chat_cannot_replace_the_cookie(client):
    # A slow first page load used to arrive after the first message and give the browser another, empty chat.
    assert "set-cookie" not in client.get("/api/chat").headers


def test_first_message_sent_again_finds_the_same_chat(client):
    mid = str(uuid.uuid4())
    send(client, "My tap leaks", mid=mid)
    client.cookies.clear()  # the answer was lost on the way, and the cookie with it
    send(client, "My tap leaks", mid=mid)
    assert [m["body"] for m in client.get("/api/chat").json()["messages"]] == ["My tap leaks"]
    assert one("select count(*) as n from requests")["n"] == 1


# --- Staff ---

@pytest.mark.parametrize("words", ["", *BLANK])
def test_blank_staff_reply_is_refused(staff, say, words):
    rid = say("My tap leaks")
    assert post(staff, rid, "reply", text=words).status_code == 422
    assert rows("select 1 from messages where sender = 'staff'") == []


def test_old_quote_is_not_sent_after_cancelling(staff, say, monkeypatch):
    rid = say("My tap leaks")
    post(staff, rid, "quote", cents=9000)
    post(staff, rid, "status", to="cancelled")
    while worker.deliver_one():
        pass
    sent = [m["body"] for m in rows("select body from messages where sender = 'system'")]
    assert len(sent) == 1 and "has been cancelled" in sent[0]
    unsent = staff.get(f"/api/staff/requests/{rid}").json()["unsent"]
    assert [u["last_error"] for u in unsent] == ["not sent: the request is already cancelled"]


@pytest.mark.parametrize("escalates", [False, True])
@pytest.mark.parametrize("action,body", [("quote", {"cents": 100}), ("status", {"to": "cancelled"}), ("reply", {"text": "Ann here"})])
def test_ai_answer_is_dropped_when_staff_acted_meanwhile(staff, say, monkeypatch, action, body, escalates):
    rid = say("My tap leaks")

    def chat(messages, tools, timeout, force=False):
        if force:
            assert post(staff, rid, action, **body).status_code == 200
            return {"message": {"content": ""}, "tokens_in": 1, "tokens_out": 1}
        call = {"function": {"name": "escalate", "arguments": {"reason": "manager", "is_emergency": False}}}
        return {"message": {"content": "" if escalates else "What is your address?", "tool_calls": [call] if escalates else []},
                "tokens_in": 1, "tokens_out": 1}
    monkeypatch.setattr(llm, "chat", chat)
    worker.answer(rid)
    said = [m["body"] for m in rows("select body from messages where sender <> 'customer' and held_reason is null")]
    assert said == (["Ann here"] if action == "reply" else [])
    assert one("select count(*) as n from messages where sender = 'customer' and processed_at is null")["n"] == 0


def test_chat_given_back_while_the_ai_thinks_is_still_answered(staff, say, monkeypatch):
    rid = say("My tap leaks")
    turns = []

    def chat(messages, tools, timeout, force=False):
        if force and not turns:
            post(staff, rid, "takeover", on=True)
            post(staff, rid, "takeover", on=False)
        turns.append(force)
        return {"message": {"content": "" if force else "What is your address?"}, "tokens_in": 1, "tokens_out": 1}
    monkeypatch.setattr(llm, "chat", chat)
    worker.run_once()
    worker.run_once()
    assert [m["body"] for m in rows("select body from messages where sender = 'ai'")] == ["What is your address?"]


@pytest.mark.parametrize("danger", [False, True])
@pytest.mark.parametrize("when", ["facts", "talk"])
def test_ai_asks_for_a_person_after_staff_gave_the_chat_back(staff, say, monkeypatch, danger, when):
    """The customer used to hear nothing, and the board did not say that anybody was needed."""
    rid = say("My tap leaks")
    acted = []

    def chat(messages, tools, timeout, force=False):
        if not acted and force == (when == "facts"):
            acted.extend(post(staff, rid, "takeover", on=on) for on in (True, False))
        call = {"function": {"name": "escalate", "arguments": {"reason": "manager", "is_emergency": danger}}}
        return {"message": {"content": "", "tool_calls": [] if force else [call]}, "tokens_in": 1, "tokens_out": 1}
    monkeypatch.setattr(llm, "chat", chat)
    worker.run_once()
    worker.run_once()
    assert len(acted) == 2
    assert [m["body"] for m in rows("select body from messages where sender = 'system'")] == [
        text.NOTICES["emergency" if danger else "handoff"]["en"]]
    assert one("select needs_person, human_takeover, is_emergency from requests") == {
        "needs_person": True, "human_takeover": True, "is_emergency": danger}


def test_ai_asks_for_a_person_after_staff_quoted(staff, say, ai, monkeypatch):
    rid = say("My tap leaks")
    ai([("escalate", {"reason": "wants a manager", "is_emergency": False})])
    inner = llm.chat
    monkeypatch.setattr(llm, "chat", lambda m, t, s, force=False: (force and post(staff, rid, "quote", cents=100), inner(m, t, s, force))[1])
    worker.answer(rid)
    assert one("select needs_person from requests")["needs_person"]  # the quote answers the customer, the board still shows it


def test_board_says_that_the_ai_did_not_check_for_danger(staff, say):
    rid = say("It is a bit odd in here")
    worker.run_once()  # the model is down
    note = [m for m in staff.get(f"/api/staff/requests/{rid}").json()["messages"] if m["held_reason"] == "handover note"]
    assert len(note) == 1 and "not checked" in note[0]["body"]


# --- Characters a database cannot store ---

ODD = ["tap\x00leak", "tap \ud83d leak"]


@pytest.mark.parametrize("words", ODD)
def test_odd_characters_are_cleaned_not_an_error(client, staff, words):
    raw = json.dumps({"id": str(uuid.uuid4()), "body": words}).encode()  # as "\u0000" or "\ud83d"
    assert client.post("/api/chat", content=raw, headers={"content-type": "application/json"}).status_code == 200
    stored = one("select id, request_id, body from messages")
    assert stored["body"].startswith("tap") and stored["body"].endswith("leak")
    for action, field in (("reply", "text"), ("status", "to")):
        raw = json.dumps({field: words}).encode()
        r = staff.post(f"/api/staff/requests/{stored['request_id']}/{action}", content=raw, headers={"content-type": "application/json"})
        assert r.status_code in (200, 409)
    raw = wa_payload(body=words)
    assert post_wa(client, raw, wa_sign(raw)).status_code == 200
    assert one("select count(*) as n from requests where channel = 'whatsapp'")["n"] == 1


def test_signed_nonsense_is_a_400(client):
    for raw in (b"hi", b"[]", b'{"entry": [{"changes": [{"value": {"messages": [{}]}}]}]}'):
        assert post_wa(client, raw, wa_sign(raw)).status_code == 400


# --- Photos ---

def test_too_large_photo_gets_a_short_answer(client):
    r = send(client, photo="A" * 13_000_000)
    assert r.status_code == 422 and r.json() == {"detail": "The photo is too large. The limit is 2 MB."}


@pytest.mark.parametrize("data", [
    b"\x89PNG\r\n\x1a\n<script>alert(1)</script>", b"\xff\xd8\xff" + b"junk" * 50, base64.b64decode(picture())[:45], b"GIF89a",
])
def test_only_pictures_that_open_are_accepted(client, data):
    send(client, "hello")
    r = send(client, photo=base64.b64encode(data).decode())
    assert r.status_code == 400 and "photo" in r.json()["detail"]
    assert rows("select 1 from attachments") == []


def test_real_jpeg_and_png_are_accepted(client):
    assert [send(client, photo=picture(kind)).status_code for kind in ("JPEG", "PNG")] == [200, 200]
    assert send(client, photo="ảnh").status_code == 400  # letters base64 does not have


@pytest.mark.parametrize("path", ["/api/chat", "/webhooks/whatsapp", "/webhooks/sms"])
@pytest.mark.parametrize("sized", [True, False])
def test_a_giant_request_is_cut_off_while_it_arrives(client, path, sized):
    """Without a login or a signature, anybody could make the API hold any amount in memory."""
    parts = (b"x" * 1_000_000 for _ in range(40))
    r = client.post(path, content=b"".join(parts) if sized else parts, headers={"content-type": "application/json"})
    assert r.status_code == 413 and "too large" in r.json()["detail"]


def flat_photo(kind, width, height, mode="RGB", **options):
    out = io.BytesIO()
    Image.new(mode, (width, height)).save(out, kind, **options)
    return base64.b64encode(out.getvalue()).decode()


@pytest.mark.parametrize("kind,width,height", [("PNG", 9400, 9400), ("PNG", 20_000, 1000), ("JPEG", 9400, 9400)])
def test_a_small_file_with_many_pixels_is_refused_before_it_is_unpacked(client, monkeypatch, kind, width, height):
    unpacked = []
    load = ImageFile.ImageFile.load
    monkeypatch.setattr(ImageFile.ImageFile, "load", lambda self: (unpacked.append(self.size), load(self))[1])
    r = send(client, photo=flat_photo(kind, width, height))
    assert r.status_code == 400 and "megapixels" in r.json()["detail"]
    assert unpacked == [] and rows("select 1 from attachments") == []


@pytest.mark.parametrize("width,height", [(4032, 3024), (3024, 4032), (1, 1280)])
def test_a_photo_straight_from_a_phone_is_accepted(client, width, height):
    assert send(client, photo=flat_photo("JPEG", width, height)).status_code == 200


def test_a_jpeg_that_repeats_its_scans_is_refused(client):
    data = base64.b64decode(flat_photo("JPEG", 4000, 3000, progressive=True))
    last = data.rindex(b"\xff\xda")
    for repeats in (30, 2000):
        bomb = data[:last] + data[last:-2] * repeats + data[-2:]
        r = send(client, photo=base64.b64encode(bomb).decode())
        assert r.status_code == 400 and "photo" in r.json()["detail"]
    # Phones that store a second picture make Pillow call the file MPO, not JPEG.
    out = io.BytesIO()
    small = Image.new("RGB", (400, 300))
    small.save(out, "MPO", save_all=True, append_images=[small], progressive=True)
    two = out.getvalue()
    assert send(client, photo=base64.b64encode(two).decode()).status_code == 200
    first, end = two.index(b"\xff\xda"), two.index(b"\xff\xd9")
    assert send(client, photo=base64.b64encode(two[:end] + two[first:end] * 30 + two[end:]).decode()).status_code == 400
    # A length field in the picture must not hide the scans that follow it.
    hidden = data[:last] + b"\xff\x01\xff\xff" + data[last:-2] * 30 + data[-2:]
    assert send(client, photo=base64.b64encode(hidden).decode()).status_code == 400


def test_two_bytes_that_look_like_a_scan_do_not_count(client):
    """A phone writes its own data into the file, and a small second picture after the first."""
    data = base64.b64decode(flat_photo("JPEG", 400, 300, progressive=True))
    note = b"\xff\xe5\xea\x62" + b"\xff\xda" * 30_000
    assert send(client, photo=base64.b64encode(data[:2] + note + data[2:] + b"\xff\xda" * 500).decode()).status_code == 200


@pytest.fixture
def slow_photos(monkeypatch):
    """Every picture takes until `free` is set."""
    free, started = threading.Event(), threading.Event()
    load = ImageFile.ImageFile.load
    monkeypatch.setattr(ImageFile.ImageFile, "load", lambda self: (started.set(), free.wait(20), load(self))[2])
    monkeypatch.setattr(chat, "PHOTO_WAIT", 0.3)
    yield started, free
    free.set()


def test_nobody_waits_long_behind_somebody_elses_photos(client, slow_photos):
    with ThreadPoolExecutor(1) as other:
        other.submit(send, TestClient(app), "mine is slow", picture())
        started, free = slow_photos
        assert started.wait(10)
        start = time.monotonic()
        assert send(client, "My tap leaks", photo=picture()).status_code == 200
        assert time.monotonic() - start < 3
        said = client.get("/api/chat").json()["messages"]
        assert [m["body"] for m in said] == ["My tap leaks", text.NOTICES["photo_busy"]["en"]] and said[0]["photo_id"] is None
        free.set()


def test_an_emergency_is_stored_before_its_photo_is_opened(client, slow_photos):
    with ThreadPoolExecutor(1) as pool:
        pool.submit(send, client, "there is a fire", picture())
        started, free = slow_photos
        assert started.wait(10)
        assert one("select is_emergency, needs_person from requests") == {"is_emergency": True, "needs_person": True}
        free.set()


def test_what_follows_an_emergency_is_not_lost_with_its_photo(client):
    send(client, "there is a fire")
    assert send(client, "It is flat 3", photo=base64.b64encode(b"junk").decode()).status_code == 200
    assert "It is flat 3" in [m["body"] for m in client.get("/api/chat").json()["messages"]]


def test_an_emergency_with_a_broken_photo_is_kept(client):
    assert send(client, "there is a fire", photo=base64.b64encode(b"junk").decode()).status_code == 200
    said = [m["body"] for m in client.get("/api/chat").json()["messages"]]
    assert said == ["there is a fire", text.NOTICES["emergency"]["en"], text.NOTICES["photo_bad"]["en"]]


def test_the_same_message_again_is_not_unpacked_again_and_counts(client, monkeypatch):
    monkeypatch.setenv("DAILY_MESSAGE_LIMIT", "1")
    unpacked, load = [], ImageFile.ImageFile.load
    monkeypatch.setattr(ImageFile.ImageFile, "load", lambda self: (unpacked.append(1), load(self))[1])
    mid = str(uuid.uuid4())
    assert [send(client, "look", photo=picture(), mid=mid).status_code for _ in range(10)] == [200] * 10
    assert unpacked == [1] and one("select count(*) as n from attachments")["n"] == 1
    assert send(client, "another", photo=picture()).status_code == 429


def test_refused_photos_count_too(client, monkeypatch):
    monkeypatch.setenv("DAILY_MESSAGE_LIMIT", "1")
    send(client, "hello")
    junk = base64.b64encode(b"junk").decode()
    assert [send(client, "look", photo=junk).status_code for _ in range(10)] == [400] * 9 + [429]


def test_over_the_limit_an_emergency_is_kept_and_its_photo_is_not(client, monkeypatch):
    monkeypatch.setenv("DAILY_MESSAGE_LIMIT", "1")
    assert [send(client, f"message {i}", photo=picture()).status_code for i in range(10)] == [200] * 10
    assert send(client, "one more", photo=picture()).status_code == 429
    for body in ("there is a fire", "", "cháy rồi"):
        assert send(client, body, photo=picture()).status_code == 200
    assert one("select count(*) as n from attachments")["n"] == 10
    chat = client.get("/api/chat").json()
    assert chat["request"]["is_emergency"]
    assert [m["body"] for m in chat["messages"] if m["sender"] == "customer"][-3:] == ["there is a fire", "[photo]", "cháy rồi"]
    assert sum(m["body"] in text.NOTICES["photo_dropped"].values() for m in chat["messages"]) == 3


# --- Language ---

@pytest.mark.parametrize("body,lang", [
    ("khong co mui gas", "vi"), ("co mui gas", "vi"), ("nha toi bi ngap", "vi"), ("I'm at 25 Trần Phú and my tap leaks", "en"),
    ("My sink leaks, 14 Nguyen Hue street", "en"), ("Có.", "vi"), ("Hello", "en"),
])
def test_language_without_accents(body, lang):
    assert text.language(body) == lang


def test_notice_to_unaccented_vietnamese_is_vietnamese(say):
    say("khong co mui gas")
    assert one("select body from messages where sender = 'system'")["body"] == text.NOTICES["emergency"]["vi"]


# --- Production start ---

@pytest.fixture
def production(monkeypatch):
    for name, value in {"APP_ENV": "production", "SECRET_KEY": "k" * 32, "STAFF_PASSWORD": "a long one", "TRUST_PROXY": "1"}.items():
        monkeypatch.setenv(name, value)
    settings.check_startup()  # this much is enough
    return monkeypatch


@pytest.mark.parametrize("name,value", [
    ("SECRET_KEY", "compose-only-secret"), ("SECRET_KEY", "dev-only-secret"), ("SECRET_KEY", "short"), ("SECRET_KEY", ""),
    ("STAFF_PASSWORD", "demo"), ("STAFF_PASSWORD", ""), ("WHATSAPP_APP_SECRET", "demo-whatsapp-secret"),
    ("WHATSAPP_VERIFY_TOKEN", "demo-verify-token"), ("TWILIO_AUTH_TOKEN", "demo-twilio-token"),
])
def test_production_refuses_values_from_this_repository(production, name, value):
    production.setenv(name, value)
    with pytest.raises(RuntimeError, match=name):
        settings.check_startup()


def test_every_published_secret_is_on_the_refused_list():
    known = {v for values in settings.PUBLISHED.values() for v in values}
    published = dict(line.split("#")[0].strip().split("=", 1) for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
                     if line and not line.startswith("#"))
    for name in settings.PUBLISHED:
        assert published[name] in known


def test_production_process_really_stops():
    env = {**os.environ, "APP_ENV": "production", "SECRET_KEY": "compose-only-secret", "STAFF_PASSWORD": "demo", "TRUST_PROXY": "1"}
    r = subprocess.run([sys.executable, "-c", "import app.main"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert r.returncode != 0 and "SECRET_KEY" in r.stderr and "STAFF_PASSWORD" in r.stderr
