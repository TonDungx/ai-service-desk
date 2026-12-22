"""Post a correctly signed fake WhatsApp or SMS message to the local API. No provider account needed.

python -m scripts.simulate_webhook whatsapp 15550100009 "My tap leaks at 4 Ash Street"
"""
import base64
import hashlib
import hmac
import json
import sys
import uuid

import httpx

from app.settings import env

channel, sender, body = sys.argv[1:4]
api, mid = env("PUBLIC_API_URL", "http://127.0.0.1:8103"), uuid.uuid4().hex
if channel == "whatsapp":
    raw = json.dumps({"entry": [{"changes": [{"value": {"messages": [
        {"from": sender, "id": f"wamid.{mid}", "type": "text", "text": {"body": body}}]}}]}]}).encode()
    mac = hmac.new(env("WHATSAPP_APP_SECRET").encode(), raw, hashlib.sha256).hexdigest()
    r = httpx.post(f"{api}/webhooks/whatsapp", content=raw, headers={"X-Hub-Signature-256": f"sha256={mac}"})
else:
    form = {"From": sender, "MessageSid": f"SM{mid}", "Body": body, "NumMedia": "0"}
    signed = f"{api}/webhooks/sms" + "".join(k + form[k] for k in sorted(form))
    mac = base64.b64encode(hmac.new(env("TWILIO_AUTH_TOKEN").encode(), signed.encode(), hashlib.sha1).digest())
    r = httpx.post(f"{api}/webhooks/sms", data=form, headers={"X-Twilio-Signature": mac.decode()})
print(r.status_code, r.text)
