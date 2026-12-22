import base64
import hashlib
import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode

from app.channels import sms, whatsapp

from .conftest import one, rows


def wa_payload(mid="wamid.1", body="My sink leaks", sender="15550001111"):
    return json.dumps({"entry": [{"changes": [{"value": {"messages": [
        {"from": sender, "id": mid, "type": "text", "text": {"body": body}}]}}]}]}).encode()


def wa_sign(raw, secret="wa-secret"):
    return "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def post_wa(client, raw, signature):
    return client.post("/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": signature} if signature else {})


def test_same_provider_id_is_stored_once(client):
    raw = wa_payload()
    for _ in range(3):
        assert post_wa(client, raw, wa_sign(raw)).status_code == 200
    assert one("select count(*) as n from messages")["n"] == 1
    assert one("select count(*) as n from requests")["n"] == 1


def test_same_provider_id_at_the_same_moment(say):
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda _: say("My sink leaks", pid="same"), range(8)))
    assert one("select count(*) as n from messages")["n"] == 1


def test_quick_messages_from_one_customer_share_one_request(say):
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda i: say(f"message {i}"), range(8)))
    assert one("select count(*) as n from requests")["n"] == 1


def test_duplicate_after_the_request_closed_opens_nothing(say):
    say("My sink leaks", pid="old")
    from app.db import tx
    with tx() as conn:
        conn.execute("update requests set status = 'cancelled'")
    assert say("My sink leaks", pid="old") is None
    assert one("select count(*) as n from requests")["n"] == 1
    assert say("Another job", pid="new") == 2


def test_whatsapp_bad_signature_is_rejected(client):
    raw = wa_payload()
    assert post_wa(client, raw, None).status_code == 403
    assert post_wa(client, raw, "sha256=00").status_code == 403
    assert post_wa(client, raw, wa_sign(raw, "other-secret")).status_code == 403
    assert post_wa(client, raw + b" ", wa_sign(raw)).status_code == 403  # one byte changed
    assert rows("select * from messages") == []


def test_no_secret_means_no_entry(client, monkeypatch):
    monkeypatch.setenv("WHATSAPP_APP_SECRET", "")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "")
    raw = wa_payload()
    assert post_wa(client, raw, wa_sign(raw, "")).status_code == 403
    assert not sms.verify("https://demo.example/webhooks/sms", b"", "x")


def test_whatsapp_receipts_and_media(client):
    receipt = json.dumps({"entry": [{"changes": [{"value": {"statuses": [{"id": "x"}]}}]}]}).encode()
    assert post_wa(client, receipt, wa_sign(receipt)).status_code == 200
    assert rows("select * from messages") == []
    photo = json.dumps({"entry": [{"changes": [{"value": {"messages": [
        {"from": "1", "id": "m", "type": "image", "image": {"id": "9", "caption": "the leak"}}]}}]}]}).encode()
    assert whatsapp.parse(photo)[0].body == "[image] the leak"


def test_whatsapp_subscribe(client):
    q = {"hub.mode": "subscribe", "hub.verify_token": "wa-verify", "hub.challenge": "42"}
    assert client.get("/webhooks/whatsapp", params=q).text == "42"
    assert client.get("/webhooks/whatsapp", params={**q, "hub.verify_token": "no"}).status_code == 403


def test_twilio_signature_matches_twilios_published_example():
    # https://www.twilio.com/docs/usage/security: URL, fields and token from the documentation.
    url = "https://mycompany.com/myapp.php?foo=1&bar=2"
    form = urlencode({"CallSid": "CA1234567890ABCDE", "Caller": "+14158675309", "Digits": "1234",
                      "From": "+14158675309", "To": "+18005551212"}).encode()
    import os
    os.environ["TWILIO_AUTH_TOKEN"], old = "12345", os.environ["TWILIO_AUTH_TOKEN"]
    try:
        assert sms.verify(url, form, "RSOYDt4T1cUTdK1PDd93/VVr8B8=")
        assert not sms.verify(url, form + b"&x=1", "RSOYDt4T1cUTdK1PDd93/VVr8B8=")
    finally:
        os.environ["TWILIO_AUTH_TOKEN"] = old


def test_sms_webhook(client):
    form = {"From": "+15550002222", "MessageSid": "SM1", "Body": "Máy lạnh không chạy", "NumMedia": "0"}
    signed = "https://demo.example/webhooks/sms" + "".join(k + form[k] for k in sorted(form))
    good = base64.b64encode(hmac.new(b"tw-secret", signed.encode(), hashlib.sha1).digest()).decode()
    assert client.post("/webhooks/sms", data=form, headers={"X-Twilio-Signature": "bad"}).status_code == 403
    assert client.post("/webhooks/sms", data=form).status_code == 403
    assert rows("select * from messages") == []
    r = client.post("/webhooks/sms", data=form, headers={"X-Twilio-Signature": good})
    assert r.status_code == 200 and r.text == "<Response/>"
    row = one("select * from requests")
    assert row["channel"] == "sms" and row["is_emergency"] is False
