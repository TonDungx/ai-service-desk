"""Connection pool and the two kinds of transaction: the server's and the AI's."""
from contextlib import contextmanager
from functools import lru_cache

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .settings import env


@lru_cache
def pool() -> ConnectionPool:
    return ConnectionPool(env("DATABASE_URL"), min_size=1, max_size=10, open=True,
                          kwargs={"row_factory": dict_row})


@contextmanager
def tx(actor: str = "server"):
    # An explicit transaction, not the pool's implicit one: on a connection left in autocommit,
    # `set local role` would do nothing and the AI would write with the server's rights.
    with pool().connection() as conn, conn.transaction():
        conn.execute("select set_config('app.actor', %s, true)", (actor,))
        yield conn


def become_ai(conn, request_id: int) -> None:
    """Drop to the ai_agent account, limited to one request, until `reset role` or the end of
    the transaction."""
    conn.execute("select set_config('app.request_id', %s, true)", (str(request_id),))
    conn.execute("set local role ai_agent")


@contextmanager
def ai_tx(request_id: int):
    with tx("ai") as conn:
        become_ai(conn, request_id)
        yield conn
