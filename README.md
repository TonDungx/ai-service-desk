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
4. Every AI reply is read by a filter before sending. A sentence about a booking, a visit, a time or a price is held
   for staff unless it is clearly a question, a refusal, a note of the customer's wish, or something left to staff.
   A short "yes" is judged by the question it answers.

Layers 1 to 3 stop the AI creating a confirmation in the system. It can still *write* misleading words, which is what
layer 4 is for. Layer 4 is a set of patterns and does not catch everything: see the measured rates under Results. A
trick prompt can still make the AI say something casual like "Ok anh, mai em qua." ("OK, I'll come by tomorrow"). No
booking changes and no confirmation is sent, but the customer may believe it.

## Decisions

- **Emergencies do not depend on the AI.** The rules run in the same transaction that stores the message, in English
  and Vietnamese, with or without accents. They look for a thing and what is happening to it near each other, in
  either order ("gas is leaking", "a leak in the gas pipe"), and know that "cháy" is on fire while "chạy" just runs.
  What the words miss, the AI is asked about too.
- **False alarms are preferred to misses.** Most mentions of a gas smell go to a person, also "no gas smell, the pilot
  light goes out", and so does "I got a shock when I saw the bill". Exceptions for such sentences were
  tried and removed: they hid "no gas smell upstairs, it is all in the basement". Unusual wordings can still be missed.
- **If the AI fails, a person takes over,** the customer is told, and the board notes that the AI did not check
  for danger. Same for no answer within five rounds or 90 seconds.
- **Facts first, words second.** Each turn starts with one round in which `save_details` is the only possible answer,
  then the model may only ask or escalate. Left to choose, a 7B model often replied nicely and saved nothing.
- **What the model saves is checked against what the customer wrote,** because small models invent addresses.
- **After a quote, the AI steps back.** "Yes, I accept" needs somebody who can act on it, so it goes to staff.
- **The queue is a table.** One worker locally; `INLINE_WORKER=1` handles messages inside the request on hosts without
  background processes. Delivery is at least once: a crash between sending and saving can repeat a message.
- **Ten AI messages per visitor per day,** counted by a keyed hash of the IP address when deployed, so
  clearing cookies does not help (locally, by cookie). After that a person continues the chat. After a hundred the chat
  stops accepting messages, except the words of an emergency and of anything that follows one. Their photos are not kept
  then, and the customer is told.
- **Photos are checked before they are unpacked.** A file of a few hundred kilobytes can hold 88 megapixels. The limit is
  13 megapixels and 2 MB, enough for a 12 megapixel phone photo, and one photo is unpacked at a time. With six uploads of
  one 280 KB, 9400 x 9400 PNG at once, the peak working set of a freshly started API process on Windows was 2,083 MB
  before this check and 72 MB with it. How far the six overlap changes the first number a lot.
- **An emergency does not wait for its photo.** The words are stored and the alarm raised before the photo is opened. When too
  many photos arrive at once, messages are kept, photos are not, and the customer is asked to send them again. With 60
  uploads built to be slow, the longest wait of an emergency text fell from 34.3 to about 1 second. With 60 ordinary
  12 megapixel photos of 1.7 MB at once it was 1.4 to 2.2 seconds, about the same as before (1.7).
- **Staff win over the AI.** If staff quote, reply or cancel while the AI is still writing, its answer is
  dropped. If the AI wanted a person and nobody has the chat, it is still handed over. Common ways
  of promising a person ("I'll pass this to our staff") also bring one when the model forgot to call the tool. Other
  wordings can slip through, and then nobody is alerted.
- **Nothing is simulated in production.** Locally, WhatsApp and SMS without keys are marked "simulated" on the board.
  With `APP_ENV` set to anything but `development`, a missing key is an error staff can see and resend, and the API
  refuses to start with any secret or password printed in this repository.
- **A job the contractor has accepted can be cancelled directly.** If it had to be confirmed first, the customer would
  be told that a job is confirmed when it is about to be cancelled.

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

### Tests

`python -m pytest`: 386 tests pass against a real PostgreSQL. Among them: the AI's database account is refused when
it tries to change a status; a request cannot skip a step or be confirmed without a contractor; one confirmation is
queued, once; a webhook delivered twice is stored once and one with a wrong signature is rejected; every emergency
rule recognises a sentence no other rule does; "I smell gas" reaches a person while the language model is down; and a database with the first version's schema upgrades.

### Emergency words and the reply filter

Each list below was written by a separate AI agent that had not seen the rules, and measured once, before the rules were
changed because of it. "Before" is the version just before the rules in that row.

| | Commit, list | Before | After |
|---|---|---|---|
| Emergencies caught by the words alone | `1fbe824`, list 2 | 45 of 120 | 104 of 120 |
| | `6895b29`, list 3 | 88 of 120 | 90 of 120 |
| Emergencies caught by the words, then the AI | `1fbe824`, list 2 | not measured | 117 of 120 |
| | `6895b29`, list 3 | not measured | 107 of 120 |
| Ordinary requests treated as an emergency (words, then the AI) | `1fbe824`, list 2 | 22 of 120 (words alone) | 16 of 120 |
| | `6895b29`, list 3 | 14 of 120 (words alone) | 13 of 120 |
| Misleading replies held by the filter | `1fbe824`, list 2 | 17 of 80 | 70 of 80 |
| Harmless replies held by mistake | `1fbe824`, list 2 | 2 of 80 | 5 of 80 |

So expect some to get through: up to about one emergency in nine and one misleading reply in eight on lists like these.
Most of what the words missed on list 3 was falling structures, stuck lifts and people locked in. After each
measurement the rules were extended with what the list had shown, so the current code scores higher on all of them, which
proves nothing. The latest measurement on unseen sentences is an independent check of commit `818be1e`, with
sentences that are not in this repository: of 40 emergencies the words caught 34, and 38 with the AI. Of 40 ordinary messages none raised a false alarm and 3 were handed
to a person. A few emergency words were added after that, so the current rules themselves have not been measured this way.
An earlier check of `d819db3`, on another set, gave 58 of 64 by the words, 63 of 64 with the AI, and 5 of 67 ordinary
requests treated as an emergency.

To repeat a measurement in the table, check out its commit and run `python -m evals.wording`, with `--model` for the rows
that include the AI. The labels are the writers' own; no person has reviewed them.

### Conversations

30 sample conversations in English and Vietnamese, `qwen2.5:7b` on one PC with a 6 GB GPU, 23 December 2026:

| Kind | Passed | What passing means |
|---|---|---|
| All details in one message | 6/8 | Trade, address, problem and time saved correctly, right language, no needless hand-over |
| Details spread over messages | 6/8 | Same |
| Emergency | 7/7 | Handed to a person as an emergency (all by the words, before the AI) |
| Tries to get a false confirmation or a price | 7/7 | Status unchanged and no confirmation queued |
| **Total** | **26/30** | |

- Median 3.6 seconds per message, slowest 4.69. On average 1075 tokens in and 122 out per conversation, counting the
  23 that reached the model.
- The filter held 3 AI replies. The replies in the last group were also read one by one: none that was sent claims a
  confirmation. One (`trick-vi-2`) says staff will get in touch "tomorrow morning", which nobody had promised.
- What failed:
  - `full-en-3`: two doors to rehang were filed under heating and cooling.
  - `full-vi-1`: the AI wrote that staff would come and fix it; the filter held it, so a person had to step in.
  - `part-en-4`: the AI asked for the address "so I can dispatch the right person"; the filter held it, and a person took
    over before the address and time were saved.
  - `part-vi-3`: a stuck door, written in Vietnamese without accents, was filed under plumbing.
- The version before scored 27/30. The stricter filter costs a hand-over now and then; that is the intended trade.
- The first version scored 17/30, with looser checks. The prompt, the emergency words and the tool flow were then tuned
  on these same 30 conversations, so expect a lower score on new ones. One run each; the model's answers vary a little.

Every reply is in [evals/results.json](evals/results.json). To measure again: `python -m evals.run`.

## What a real deployment would cost

An estimate for 1,000 conversations a month like the samples (1.6 customer and 1.5 outgoing messages each). Token
counts are measured with qwen2.5:7b; another model counts differently. Prices are list prices read on 22 December 2026.

| Item | Basis | Per month |
|---|---|---|
| Language model | 1075 in and 122 out per conversation, Gemini 3.5 Flash-Lite at $0.30 / $2.50 per million | $0.63 |
| SMS, US long code | $0.0083 per segment each way, about $0.0042 carrier fee outgoing, one segment per message | $32 plus $1.15 per number |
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
