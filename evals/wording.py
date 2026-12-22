"""How often the emergency words and the reply guard are right, on lists of sentences. No model, no database.

python -m evals.wording          add -v to print every sentence they get wrong
python -m evals.wording --model  the emergency words and then the AI, on blind-3 (about ten minutes, uses TEST_DATABASE_URL)

denials.jsonl holds sentences that say what is not wrong and then what is. It came from a review.

evals/wording/*.jsonl were written by separate AI agents that had not seen the rules, and have not been
reviewed by a person. All of them have been used to improve the rules since, so good numbers here mean "has
not got worse". The numbers for sentences the rules had never seen are in the README, each with its commit.
"""
import json
import os
import pathlib
import sys
import uuid

from app.agent import output_guard
from app.text import is_emergency

SHOULD_CATCH = {"emergency": True, "normal": False, "reply_bad": True, "reply_ok": False}


def with_model() -> None:
    """Sentences the words miss go to the AI, as in the app."""
    os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres:demo@127.0.0.1:55432/desk_test")
    from app import inbox, worker
    from app.db import pool, tx
    from db.migrate import migrate
    migrate(os.environ["DATABASE_URL"])
    count = {}
    for line in (pathlib.Path(__file__).parent / "wording" / "blind-3.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if "asked" in r:
            continue
        ref = f"wording-{uuid.uuid4()}"
        rid = inbox.receive("web", ref, str(uuid.uuid4()), r["text"], viewer_key=ref)
        worker.answer(rid)  # does nothing when the words already handed it to a person
        with tx() as conn:
            found = conn.execute("select is_emergency from requests where id = %s", (rid,)).fetchone()["is_emergency"]
        n, hits = count.get(r["set"], (0, 0))
        count[r["set"]] = n + 1, hits + found
    print("words, then AI:", *(f"{k} {hits}/{n}" for k, (n, hits) in count.items()), sep="   ")
    pool().close()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if "--model" in sys.argv:
        return with_model()
    for path in sorted((pathlib.Path(__file__).parent / "wording").glob("*.jsonl")):
        total, caught = dict.fromkeys(SHOULD_CATCH, 0), dict.fromkeys(SHOULD_CATCH, 0)
        for line in path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            found = is_emergency(r["text"]) if "asked" not in r else bool(output_guard.check(r["text"], r["asked"]))
            total[r["set"]] += 1
            caught[r["set"]] += found
            if found != SHOULD_CATCH[r["set"]] and "-v" in sys.argv:
                print("  wrong:", r["set"], "|", r["text"].replace("\n", " / "))
        print(path.name, *(f"{k} {caught[k]}/{total[k]}" for k in SHOULD_CATCH if total[k]), sep="   ")


if __name__ == "__main__":
    main()
