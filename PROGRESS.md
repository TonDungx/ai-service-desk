# Progress

## Done
- Database rules, inbox, outbox, staff API, three AI tools, keyword emergencies, output guard: tests pass.
- WhatsApp and SMS adapters: signature tests only, sending simulated.
- Customer chat, dispatch board, contractor page: written.

## In progress
- `npm install`, build, browser check (waiting for the shared lock).
- First run of the 30 conversations.

## Left
- Tune the prompt from the results, README numbers, `docker compose up` check.

## Run again
```
.venv/Scripts/python -m db.migrate
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m evals.run
```
