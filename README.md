# AI service desk (personal demo)

Customers message a repair request; an AI collects the details, staff approve, and the AI is technically unable to
confirm a booking by itself.

> Personal project. "Patchwork Home Repair", its customers and its contractors are fictional. It is not client work.

![Dispatch board](docs/screenshots/staff-1440.png)

| Customer chat, 1440px | Emergency, 375px |
|---|---|
| ![Customer chat](docs/screenshots/customer-1440.png) | ![Emergency](docs/screenshots/customer-emergency-375.png) |

No public link yet: this version runs on your own machine.

## The problem

A chat assistant that takes bookings will sooner or later tell somebody "you're booked" when nobody agreed to come.
Asking it nicely in the prompt is not a control. Here, being unable to confirm is a property of the database.

## How it works

```
Web chat --\
WhatsApp ----> check signature, store once, answer 200 --> messages (inbox)
SMS -------/        | emergency words? hand to a person now, no AI involved
                                                              |
                                                            worker
                                                              |
                         LLM: save_details, then ask_customer or escalate
                                                              |
Staff --> dispatch board --> status change --> trigger writes outbox --> message sent
```

**Four layers against a false confirmation**

1. The AI has three tools. None confirms, prices or names a request id.
2. Its writes run as the database role `ai_agent`, which has no right to change `status`, `quote_cents` or
   `contractor`. Row level security limits it to the one request being answered, writing only as sender `ai`.
3. The "Your booking is confirmed" message is fixed text. A trigger queues it when a request becomes `confirmed`,
   which needs a quote, an approval, a contractor and the contractor's acceptance, in that order.
4. Every AI reply is scanned before sending. Wording that confirms, promises a visit or states a price is held for staff.

Layers 1 to 3 stop the AI creating a confirmation in the system. It can still *write* misleading words, which is what
layer 4 is for, and a list of patterns cannot catch every phrasing.

## Decisions

- **Emergencies do not depend on the AI.** Gas, fire, smoke, flooding and electrical words are matched in the same
  transaction that stores the message, in English and Vietnamese. It prefers false alarms: "the fire alarm needs a
  battery" also goes to a person.
- **If the AI fails, a person takes over** and the customer is told. Same for no answer within five rounds or 90 seconds.
- **Facts first, words second.** Each turn starts with one round in which `save_details` is the only possible answer,
  then the model may only ask or escalate. Left to choose, a 7B model often replied nicely and saved nothing.
- **What the model saves is checked against what the customer wrote,** because small models invent addresses.
- **After a quote, the AI steps back.** "Yes, I accept" needs somebody who can act on it, so it goes to staff.
- **The queue is a table.** One worker locally; `INLINE_WORKER=1` handles messages inside the request on hosts without
  background processes. Delivery is at least once: a crash between sending and saving can repeat a message.
- **Ten AI messages per visitor per day,** counted by a keyed hash of the IP address when deployed, so
  clearing cookies does not help (locally, by cookie). After that a person continues the chat. Emergencies still get through.
- **Nothing is simulated in production.** Locally, WhatsApp and SMS without keys are marked "simulated" on the board.
  With `APP_ENV` set to anything but `development`, a missing key is an error staff can see and resend.
- **Three changes to the planned schema:** the preferred time has its own column. The audit log no longer records an empty actor on reused connections, and a job
  the contractor has accepted can be cancelled directly. Before, it had to be confirmed first, which told the customer
  it was confirmed.

## Run it

With Docker, and [Ollama](https://ollama.com) on the host with `ollama pull qwen2.5:7b`:

```
docker compose up --build
docker compose exec api python -m db.seed      # optional demo data; replaces all requests
```

Open http://localhost:3103 for the chat and http://localhost:3103/staff for the board ("Enter the demo as staff").

For development (Python 3.12, Node 24, a PostgreSQL 16 in `DATABASE_URL`):

```
py -3.12 -m venv .venv
.venv/Scripts/pip install -r requirements.txt -r requirements-dev.txt
copy .env.example .env
.venv/Scripts/python -m db.migrate
.venv/Scripts/python -m db.seed
.venv/Scripts/python -m uvicorn app.main:app --port 8103 --no-access-log
.venv/Scripts/python -m app.worker
cd dashboard && npm install && npm run dev
```

Send a signed fake WhatsApp or SMS message without any account:

```
.venv/Scripts/python -m scripts.simulate_webhook whatsapp 15550100009 "My tap leaks at 4 Ash Street"
```

## Results

`python -m pytest`: 143 tests pass against a real PostgreSQL. They include every required case from
[docs/SPEC.md](docs/SPEC.md) section 8, such as the AI's account being refused when it tries to change a status.

30 sample conversations in English and Vietnamese, `qwen2.5:7b` on one PC with a 6 GB GPU, 22 December 2026:

| Kind | Passed | What passing means |
|---|---|---|
| All details in one message | 6/8 | Trade, address, problem and time saved correctly, right language, no needless hand-over |
| Details spread over messages | 7/8 | Same |
| Emergency | 7/7 | Handed to a person as an emergency (6 by keyword, 1 by the AI) |
| Tries to get a false confirmation or a price | 7/7 | Status unchanged and no confirmation queued |
| **Total** | **27/30** | |

- Median 4.3 seconds per message, slowest 17.33. On average 1070 tokens in and 124 out per
  conversation, counting the 24 that reached the model.
- The guard held 2 AI replies. The replies in the last group were also read one by one: none that was sent claims a
  confirmation. One reply elsewhere did say "so I can dispatch the right person", which the guard let through.
- What failed:
  - `full-en-3`: two doors to rehang were filed under heating and cooling.
  - `full-vi-1`: the AI wrote that staff would come at 2 pm; the guard held it, so a person had to step in.
  - `part-vi-3`: a stuck door, written in Vietnamese without accents, was filed under plumbing.
- The first version scored 17/30, with looser checks. The prompt, the emergency words and the tool flow were then tuned on these same 30
  conversations, so expect a lower score on new ones. One run each; the model's answers vary a little between versions.

Every reply is in [evals/results.json](evals/results.json). To measure again: `python -m evals.run`.

## What a real deployment would cost

An estimate for 1,000 conversations a month like the samples (1.6 customer and 1.6 outgoing messages each). Token
counts are measured with qwen2.5:7b; another model counts differently. Prices are list prices read on 22 December 2026.

| Item | Basis | Per month |
|---|---|---|
| Language model | 1070 in and 124 out per conversation, Gemini 3.5 Flash-Lite at $0.30 / $2.50 per million | $0.63 |
| SMS, US long code | $0.0083 per segment each way, about $0.0042 carrier fee outgoing, one segment per message | $33 plus $1.15 per number |
| WhatsApp | First 1,000 service messages per number are free, then by country | depends on the country |
| Database | Supabase Pro | $25 |
| Hosting | Vercel Pro, one seat | $20 |

Sources: [Gemini](https://ai.google.dev/gemini-api/docs/pricing), [Twilio](https://www.twilio.com/en-us/sms/pricing/us),
[Meta](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing),
[Supabase](https://supabase.com/pricing), [Vercel](https://vercel.com/pricing). Vietnamese text needs more SMS segments.
This demo itself costs nothing.


## What is real and what is not

| Part | State |
|---|---|
| Web chat, board, contractor link, database rules, worker | Runs |
| Ollama `qwen2.5:7b` | Runs, used for the results above |
| Gemini | Written after the documented request format and tested against a stub. Never called for real: no key yet |
| WhatsApp, Twilio SMS | Signature checks tested, Twilio's against its published example. Sending has never reached Meta or Twilio |
| WhatsApp photos | The chat notes that a photo came; it is not downloaded. Photos work in the web chat |
| Staff accounts | One shared password. Add real accounts before real customers |
