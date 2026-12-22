# Progress

## Done
- Step 1, core without AI: database rules, chat, board, contractor link, history. Tests pass.
- Step 2, AI: three tools, five rounds, 90 second limit, hand-over on failure, ten messages per visitor per day.
- WhatsApp and SMS adapters: signatures tested, sending simulated.
- Browser walkthrough in Chrome at 1440px and 375px: passes (`python -m scripts.e2e`).
  Includes a customer photo, a staff reply, a simulated WhatsApp delivery and a cancellation.
- `docker compose up --build`: builds, starts, answers one message through the web port.

- Step 3, the 30 conversations: 27/30 on commit 4bb0cc1. Earlier versions: 17, 26, 24, 27, 23 (checks became stricter
  after the second).

## In progress
- Nothing.

## Left
- Not run for real: Gemini, WhatsApp and Twilio sending. They need keys.
- Steps 4 to 6 from the spec: real WhatsApp number, Twilio trial, Vercel with GitHub Actions and a daily data reset.
- Known weak spot: the 7B model files some jobs under the wrong trade. Staff see the customer's words next to it.
  In the walkthrough an air conditioner ("máy lạnh") was filed as an appliance.

## Run again
```
.venv/Scripts/python -m db.migrate
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m evals.run        # needs Ollama; do not run pytest at the same time, both use desk_test
.venv/Scripts/python -m scripts.e2e      # needs API, worker, web and Ollama running
```
