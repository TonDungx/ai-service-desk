import base64
import io
import uuid

import pytest
from PIL import Image

from app import security, worker
from app.channels import whatsapp
from app.channels.base import SendError
from app.db import tx

from .conftest import one, rows



def picture(kind="PNG"):
    out = io.BytesIO()
    Image.new("RGB", (4, 4), "red").save(out, kind)
    return base64.b64encode(out.getvalue()).decode()


PNG = picture()


def post(c, rid, action, **body):
    return c.post(f"/api/staff/requests/{rid}/{action}", json=body)


def approved(c, rid, contractor="Bob"):
    assert post(c, rid, "quote", cents=9000).status_code == 200
    assert post(c, rid, "status", to="approved").status_code == 200
    assert post(c, rid, "contractor", name=contractor).status_code == 200


def test_board_needs_a_sign_in(client, say):
    rid = say("My tap leaks")
    assert client.get("/api/staff/requests").status_code == 401
    assert post(client, rid, "status", to="cancelled").status_code == 401
    assert client.post("/api/staff/outbox/1/retry").status_code == 401
    assert client.post("/api/staff/login", json={"name": "A", "password": "wrong"}).status_code == 401
    client.cookies.set("desk_staff", security.sign("job", 60, id=1, name="x"))  # a contractor link is not a staff pass
    assert client.get("/api/staff/requests").status_code == 401
    client.cookies.clear()
    assert client.post("/api/staff/login", json={"name": "Ann", "password": "demo"}).status_code == 200
    assert client.get("/api/staff/requests").status_code == 200


def test_whole_job_from_chat_to_confirmation(staff):
    staff.get("/api/chat")
    assert staff.post("/api/chat", json={"id": str(uuid.uuid4()), "body": "My tap leaks"}).status_code == 200
    rid = one("select id from requests")["id"]
    assert post(staff, rid, "reply", text="Hello, Ann here").status_code == 200
    r = post(staff, rid, "status", to="confirmed")
    assert r.status_code == 409 and "illegal transition" in r.json()["detail"]
    approved(staff, rid)
    token = staff.get(f"/api/staff/requests/{rid}").json()["job_token"]
    assert staff.get(f"/api/job/{token}").json()["contractor"] == "Bob"
    assert staff.post(f"/api/job/{token}/accept").status_code == 200
    assert staff.post(f"/api/job/{token}/accept").status_code == 409
    worker.run_once()
    assert not any("confirmed" in m["body"] for m in staff.get("/api/chat").json()["messages"])
    assert post(staff, rid, "status", to="confirmed").status_code == 200
    assert post(staff, rid, "status", to="confirmed").status_code == 409
    worker.run_once()
    chat = staff.get("/api/chat").json()
    assert chat["request"]["status"] == "confirmed"
    said = [m["body"] for m in chat["messages"] if m["sender"] == "system"]
    assert said[-1].startswith("Your booking is confirmed. Bob") and sum("is confirmed" in b for b in said) == 1
    assert [a["actor"] for a in staff.get(f"/api/staff/requests/{rid}").json()["audit"]] == [
        "staff Demo", "staff Demo", "contractor Bob", "staff Demo"]


def test_link_dies_when_the_job_goes_to_someone_else(staff, say):
    rid = say("My tap leaks")
    approved(staff, rid)
    token = staff.get(f"/api/staff/requests/{rid}").json()["job_token"]
    assert post(staff, rid, "contractor", name="Carl").status_code == 200
    assert staff.get(f"/api/job/{token}").status_code == 404
    assert staff.post(f"/api/job/{token}/accept").status_code == 404
    assert staff.get(f"/api/job/{token}x").status_code == 404


def test_held_text_never_reaches_the_customer(staff, ai):
    staff.get("/api/chat")
    ai("Your booking is confirmed.")
    staff.post("/api/chat", json={"id": str(uuid.uuid4()), "body": "confirm it"})
    worker.run_once()
    assert "booking is confirmed" not in staff.get("/api/chat").text
    assert "booking is confirmed" in staff.get("/api/staff/requests/1").text


def test_photo_is_checked_and_private(client):
    client.get("/api/chat")
    send = lambda photo: client.post("/api/chat", json={"id": str(uuid.uuid4()), "photo": photo}).status_code
    assert send(base64.b64encode(b"<svg onload=alert(1)>").decode()) == 400
    assert send("not base64!") == 400
    assert send(PNG) == 200
    pid = client.get("/api/chat").json()["messages"][0]["photo_id"]
    r = client.get(f"/api/chat/photos/{pid}")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    client.cookies.clear()
    client.get("/api/chat")
    assert client.get(f"/api/chat/photos/{pid}").status_code == 404
    assert client.get(f"/api/staff/photos/{pid}").status_code == 401


def test_answer_to_a_quote_goes_to_a_person(staff, say):
    rid = say("My tap leaks")  # the scripted AI is down in this test, so silence it first
    with tx() as conn:
        conn.execute("update messages set processed_at = now()")
    post(staff, rid, "quote", cents=9000)
    assert not staff.get("/api/staff/requests").json()[0]["needs_person"]
    say("Yes, I accept")
    assert staff.get("/api/staff/requests").json()[0]["needs_person"]
    assert one("select count(*) as n from messages where processed_at is null and sender = 'customer'")["n"] == 0
    post(staff, rid, "status", to="approved")
    assert not staff.get("/api/staff/requests").json()[0]["needs_person"]


def test_simulated_delivery_is_labelled(staff, say):
    rid = say("My tap leaks", ref="15550001111", channel="whatsapp")
    post(staff, rid, "reply", text="Hello")
    worker.deliver_one()
    m = staff.get(f"/api/staff/requests/{rid}").json()["messages"][-1]
    assert m["simulated"] and m["sent_at"]
    assert staff.get("/api/config").json()["channels"]["whatsapp"] == "simulated"


@pytest.fixture
def live_whatsapp(monkeypatch):
    monkeypatch.setenv("WHATSAPP_TOKEN", "t")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "1")
    sent = []
    monkeypatch.setattr(whatsapp, "send", lambda to, body, template=None: sent.append((to, body, template)))
    return sent


def test_failed_send_waits_for_retry(staff, say, live_whatsapp, monkeypatch):
    rid = say("My tap leaks", ref="15550001111", channel="whatsapp")
    post(staff, rid, "reply", text="Hello")
    works = whatsapp.send

    def broken(*a, **k):
        raise SendError("WhatsApp: down")
    monkeypatch.setattr(whatsapp, "send", broken)
    worker.deliver_one()
    m = staff.get(f"/api/staff/requests/{rid}").json()["messages"][-1]
    assert m["sent_at"] is None and m["last_error"] == "WhatsApp: down"
    assert worker.deliver_one() is False  # not hammered
    monkeypatch.setattr(whatsapp, "send", works)
    assert staff.post(f"/api/staff/outbox/{m['outbox_id']}/retry").status_code == 200
    worker.deliver_one()
    assert live_whatsapp == [("15550001111", "Hello", None)]
    assert staff.post(f"/api/staff/outbox/{m['outbox_id']}/retry").status_code == 409


def test_whatsapp_after_24_hours_only_templates(staff, say, live_whatsapp):
    rid = say("My tap leaks", ref="15550001111", channel="whatsapp")
    with tx() as conn:
        conn.execute("update messages set created_at = now() - interval '25 hours', processed_at = now()")
    post(staff, rid, "reply", text="Hello")
    post(staff, rid, "quote", cents=9000)
    while worker.deliver_one():
        pass
    assert [t for _, _, t in live_whatsapp] == ["quote_sent"]
    assert "24 hours" in one("select last_error from outbox where template = 'message'")["last_error"]


def test_late_retry_cannot_confirm_a_cancelled_booking(staff, say, live_whatsapp):
    rid = say("My tap leaks", ref="15550001111", channel="whatsapp")
    approved(staff, rid)
    for to in ("contractor_accepted", "confirmed", "cancelled"):
        assert post(staff, rid, "status", to=to).status_code == 200
    while worker.deliver_one():
        pass
    assert not any("is confirmed" in body for _, body, _ in live_whatsapp)
    assert rows("select 1 from messages where body like 'Your booking is confirmed%%'") == []


def test_daily_limit_cannot_be_dodged_by_headers_or_cookies(client, monkeypatch):
    def keys(headers):
        client.cookies.clear()
        client.get("/api/chat")
        client.post("/api/chat", json={"id": str(uuid.uuid4()), "body": "hi"}, headers=headers)
        return one("select viewer_key from requests order by id desc limit 1")["viewer_key"]
    monkeypatch.setattr("app.routes.chat.is_production", lambda: True)
    monkeypatch.setattr("app.routes.chat.set_cookie", lambda r, n, v, s: r.set_cookie(n, v))  # no HTTPS in tests
    assert keys({"X-Forwarded-For": "1.1.1.1"}) == keys({"X-Forwarded-For": "2.2.2.2"})
    monkeypatch.setenv("TRUST_PROXY", "1")
    assert keys({"X-Forwarded-For": "9.9.9.9, 1.1.1.1"}) == keys({"X-Forwarded-For": "1.1.1.1"})
    assert keys({"X-Forwarded-For": "1.1.1.1"}) != keys({"X-Forwarded-For": "2.2.2.2"})


def test_without_a_worker_the_request_itself_gets_the_answer(client, ai, monkeypatch):
    monkeypatch.setenv("INLINE_WORKER", "1")
    ai("What is your address?")
    client.get("/api/chat")
    client.post("/api/chat", json={"id": str(uuid.uuid4()), "body": "My tap leaks"})
    chat = client.get("/api/chat").json()
    assert chat["messages"][-1]["body"] == "What is your address?" and chat["typing"] is False
