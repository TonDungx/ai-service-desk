# Progress

## Done
- Step 1, core without AI: database rules, chat, board, contractor link, history. Tests pass.
- Step 2, AI: three tools, five rounds, 90 second limit, hand-over on failure, ten messages per visitor per day.
- WhatsApp and SMS adapters: signatures tested, sending simulated.
- Browser walkthrough in Chrome at 1440px and 375px: passes (`python -m scripts.e2e`).
- `docker compose up --build`: builds, starts, answers one message through the web port.

## In progress
- Step 3: the 30 conversations. First run 17/30; the tool loop was changed because of it, second run pending.

## Left
- README numbers. Later steps from the spec (real WhatsApp, Twilio, Vercel) need accounts.

## Run again
```
.venv/Scripts/python -m db.migrate
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m evals.run        # needs Ollama; do not run pytest at the same time, both use desk_test
.venv/Scripts/python -m scripts.e2e      # needs API, worker, web and Ollama running
```
