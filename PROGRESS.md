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
  - Emergencies in any word order, spacing or accents; the whole message is checked, however long.
  - The reply filter holds statements about bookings, visits, times and prices by default, and a bare "yes" to a booking question.
  - An emergency is never refused by the daily limit. Production refuses to start when all visitors would share one limit.
  - A contractor needs a readable name, in the app and in the database; upgrading repairs older data.
  - A message can be sent before the page has finished loading. The chat follows new answers and photos.
  - Blank staff replies, outdated quotes, AI answers that arrive after staff acted, unusual characters, files that only
    pretend to be pictures, too large photos, Vietnamese without accents, secrets copied from this repository.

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
