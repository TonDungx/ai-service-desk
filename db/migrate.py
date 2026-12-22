"""Apply db/migrations/*.sql in order, once each. Usage: python db/migrate.py [--reset]"""
import os
import pathlib
import sys

import psycopg
from dotenv import load_dotenv


def migrate(url: str, reset: bool = False) -> list[str]:
    done = []
    with psycopg.connect(url) as conn:
        if reset:
            conn.execute("drop schema public cascade; create schema public")
        conn.execute("select pg_advisory_xact_lock(3103)")
        conn.execute("create table if not exists schema_migrations (name text primary key)")
        conn.execute("alter table schema_migrations enable row level security")
        for f in sorted((pathlib.Path(__file__).parent / "migrations").glob("*.sql")):
            if conn.execute("select 1 from schema_migrations where name = %s", (f.name,)).fetchone():
                continue
            conn.execute(f.read_text(encoding="utf-8"))
            conn.execute("insert into schema_migrations values (%s)", (f.name,))
            done.append(f.name)
    return done


if __name__ == "__main__":
    load_dotenv()
    print("applied:", migrate(os.environ["DATABASE_URL"], "--reset" in sys.argv) or "nothing new")
