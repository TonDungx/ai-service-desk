import os
import uuid

os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres:demo@127.0.0.1:55432/desk_test")
os.environ.update(APP_ENV="development", INLINE_WORKER="0", DAILY_MESSAGE_LIMIT="10", DEMO_LOGIN="1",
                  STAFF_PASSWORD="demo", SECRET_KEY="test", LLM_PROVIDER="ollama", GEMINI_API_KEY="",
                  WHATSAPP_APP_SECRET="wa-secret", WHATSAPP_VERIFY_TOKEN="wa-verify", WHATSAPP_TOKEN="",
                  TWILIO_AUTH_TOKEN="tw-secret", TWILIO_ACCOUNT_SID="", PUBLIC_API_URL="https://demo.example")

import pytest
from fastapi.testclient import TestClient

from app import inbox
from app.agent import llm
from app.db import pool, tx
from app.main import app
from db.migrate import migrate


@pytest.fixture(scope="session", autouse=True)
def database():
    migrate(os.environ["DATABASE_URL"], reset=True)
    yield
    pool().close()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    with tx() as conn:
        conn.execute("truncate requests, messages, outbox, audit_log, attachments restart identity cascade")

    def no_llm(*a, **k):
        raise llm.LLMError("tests must not call a real model")
    monkeypatch.setattr(llm, "chat", no_llm)


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def staff(client):
    assert client.post("/api/staff/demo").status_code == 200
    return client


@pytest.fixture
def say():
    """Send one customer message; returns the request id."""
    def _say(body, ref="customer-1", channel="web", pid=None, **kw):
        return inbox.receive(channel, ref, pid or str(uuid.uuid4()), body, **kw)
    return _say


@pytest.fixture
def ai(monkeypatch):
    """Script the model. `facts` answers the save_details round; each other item is a list of
    (tool, args), a plain string, or an exception."""
    def _ai(*script, facts=None):
        steps = iter(script)

        def chat(messages, tools, timeout, force=False):
            assert [t["function"]["name"] for t in tools] == (["save_details"] if force else ["ask_customer", "escalate"])
            step = [("save_details", facts or {})] if force else next(steps)
            if isinstance(step, Exception):
                raise step
            message = ({"role": "assistant", "content": step} if isinstance(step, str) else
                       {"role": "assistant", "content": "",
                        "tool_calls": [{"function": {"name": n, "arguments": a}} for n, a in step]})
            return {"message": message, "tokens_in": 1, "tokens_out": 1}
        monkeypatch.setattr(llm, "chat", chat)
    return _ai


def one(sql, *params):
    with tx() as conn:
        return conn.execute(sql, params).fetchone()


def rows(sql, *params):
    with tx() as conn:
        return conn.execute(sql, params).fetchall()
