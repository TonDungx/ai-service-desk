# Progress

## Done
- Step 1, core without AI: database rules, chat, board, contractor link, history. Tests pass.
- Step 2, AI: three tools, five rounds, 90 second limit, hand-over on failure, ten messages per visitor per day.
- WhatsApp and SMS adapters: signatures tested, sending simulated.
- Browser walkthrough in Chrome at 1440px and 375px: passes (`python -m scripts.e2e`).
  Includes a customer photo, a staff reply, a simulated WhatsApp delivery and a cancellation.
- `docker compose up --build`: builds, starts, answers one message through the web port.

- Step 3, the 30 conversations: 26/30 on the current code. Earlier versions: 17, 26, 24, 27, 23, 27 (checks became
  stricter after the second; the reply filter became stricter before the last).

- Review fixes, each with a test in `tests/test_regressions.py`:
  - Emergencies: the thing and what happens to it in either order, with or without accents, in the whole message however
    long. This misses some; the README has the measured rates.
  - The reply filter holds statements about bookings, visits, times and prices by default, and a bare "yes" to a booking question.
  - An emergency is never refused by the daily limit. Production refuses to start when all visitors would share one limit.
  - A contractor needs a readable name, in the app and in the database; upgrading repairs older data.
  - A message can be sent before the page has finished loading. The chat follows new answers and photos.
  - Blank staff replies, outdated quotes, AI answers that arrive after staff acted, unusual characters, files that only
    pretend to be pictures, too large photos, Vietnamese without accents, secrets copied from this repository.
- Second review, with tests in the same file and in `tests/test_emergency_rules.py`:
  - The rule for a stuck elevator could never match. Shocks from any appliance count.
  - Photos with a huge number of pixels, JPEGs that repeat their scans, and giant requests are refused before they
    cost memory or time. Over the daily limit an emergency keeps its words and loses its photo, and the customer is told.
  - The AI asking for a person after staff gave the chat back is no longer lost.
  - Very long thin photos can be attached. The walkthrough can run again without resetting the data.
- Third review:
  - Exceptions meant to reduce false alarms hid real emergencies and are gone. `tests/flagged_by_6869c05.jsonl` holds
    550 sentences that raised the alarm before; all of them must keep doing so.
  - Slow photos cannot delay an emergency. Repeated and refused photos count toward the daily limit.
  - Common ways of promising a person bring one. Other wordings can slip through.
- Last check: a few more words for gas, seizures and broken gas meters, and more ways of promising a person.

## In progress
- Nothing.

## Left
- Not run for real: Gemini, WhatsApp and Twilio sending. They need keys.
- Going online: a real WhatsApp test number, a Twilio trial, hosting with a daily reset of the demo data.
- Known weak spot: the 7B model files some jobs under the wrong trade. Staff see the customer's words next to it.
  In the walkthrough an air conditioner ("máy lạnh") was filed as an appliance.

## Run again
```
.venv/Scripts/python -m db.migrate
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m evals.wording    # emergency words and reply filter, no model needed
.venv/Scripts/python -m evals.run        # needs Ollama; do not run pytest at the same time, both use desk_test
.venv/Scripts/python -m scripts.e2e      # needs API, worker, web and Ollama running
```
