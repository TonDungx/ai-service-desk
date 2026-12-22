"""The rules that hold even if every line of Python is wrong."""
import psycopg
import pytest

from app.db import ai_tx, tx

from .conftest import one, rows


def step(rid, to, actor="staff Test", **columns):
    sets = "".join(f", {k} = %({k})s" for k in columns)
    with tx(actor) as conn:
        conn.execute(f"update requests set status = %(to)s{sets} where id = %(id)s", {"to": to, "id": rid, **columns})


@pytest.mark.parametrize("column,value", [("status", "'confirmed'"), ("status", "'quoted'"),
                                          ("quote_cents", "100"), ("contractor", "'Bob'")])
def test_ai_account_cannot_touch_status_quote_or_contractor(say, column, value):
    rid = say("my tap leaks")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with ai_tx(rid) as conn:
            conn.execute(f"update requests set {column} = {value} where id = %s", (rid,))
    assert one("select status from requests")["status"] == "requested"


@pytest.mark.parametrize("sql", [
    "insert into outbox (request_id, template) values ({rid}, 'booking_confirmed')",
    "insert into messages (request_id, sender, body) values ({rid}, 'system', 'Your booking is confirmed')",
    "insert into messages (request_id, sender, body) values ({rid}, 'staff', 'Your booking is confirmed')",
    "insert into messages (request_id, sender, body) values ({other}, 'ai', 'hello')",
    "insert into requests (channel, customer_ref) values ('web', 'x')",
    "insert into allowed_transitions values ('requested', 'confirmed')",
    "delete from messages",
    "select * from attachments",
])
def test_ai_account_cannot_go_around_the_rules(say, sql):
    rid, other = say("my tap leaks"), say("other", ref="customer-2")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with ai_tx(rid) as conn:
            conn.execute(sql.format(rid=rid, other=other))


def test_ai_account_sees_and_edits_only_its_own_request(say):
    rid, other = say("my tap leaks"), say("other", ref="customer-2")
    with ai_tx(rid) as conn:
        assert [r["id"] for r in conn.execute("select id from requests")] == [rid]
        assert conn.execute("update requests set address = 'x' where id = %s", (other,)).rowcount == 0
        assert conn.execute("update requests set address = 'x' where id = %s", (rid,)).rowcount == 1


def test_requested_cannot_jump_to_confirmed(say):
    rid = say("my tap leaks")
    with pytest.raises(psycopg.errors.RaiseException, match="illegal transition requested -> confirmed"):
        step(rid, "confirmed", contractor="Bob", quote_cents=100)
    assert one("select status from requests")["status"] == "requested"
    assert rows("select * from outbox") == []


def test_quote_needs_an_amount(say):
    with pytest.raises(psycopg.errors.RaiseException, match="quote is missing"):
        step(say("my tap leaks"), "quoted")


def test_confirm_without_contractor_is_blocked(say):
    rid = say("my tap leaks")
    step(rid, "quoted", quote_cents=9000)
    step(rid, "approved")
    step(rid, "contractor_accepted", contractor="Bob")
    with tx() as conn:
        conn.execute("update requests set contractor = null where id = %s", (rid,))
    with pytest.raises(psycopg.errors.RaiseException, match="contractor is missing"):
        step(rid, "confirmed")
    assert rows("select * from outbox where template = 'booking_confirmed'") == []


def test_valid_confirm_queues_one_message_and_is_logged(say):
    rid = say("my tap leaks")
    step(rid, "quoted", quote_cents=9000)
    step(rid, "approved")
    step(rid, "contractor_accepted", actor="contractor Bob", contractor="Bob")
    step(rid, "confirmed")
    step(rid, "confirmed")  # a second click changes nothing
    assert len(rows("select * from outbox where template = 'booking_confirmed'")) == 1
    log = rows("select actor, old_status, new_status from audit_log order by id")
    assert [r["new_status"] for r in log] == ["quoted", "approved", "contractor_accepted", "confirmed"]
    assert log[2]["actor"] == "contractor Bob" and log[3] == {
        "actor": "staff Test", "old_status": "contractor_accepted", "new_status": "confirmed"}


def test_actor_is_never_blank_on_a_reused_connection(say):
    rid = say("my tap leaks")
    from app.db import pool
    with pool().connection() as conn:
        with conn.transaction():
            conn.execute("select set_config('app.actor', 'someone', true)")
        with conn.transaction():
            conn.execute("update requests set status = 'cancelled' where id = %s", (rid,))
    assert one("select actor from audit_log")["actor"] == "unknown"


def test_migrations_can_run_again():
    import os

    from db.migrate import migrate
    assert migrate(os.environ["DATABASE_URL"]) == []
    migrate(os.environ["DATABASE_URL"], reset=True)  # the ai_agent role already exists here


def test_ai_account_is_limited_even_on_an_autocommit_connection(say):
    from app.db import pool
    rid = say("my tap leaks")
    with pool().connection() as conn:
        conn.autocommit = True
    with ai_tx(rid) as conn:
        assert conn.execute("select current_user as u").fetchone()["u"] == "ai_agent"
