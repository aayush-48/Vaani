# Vaani – multilingual inbound voice agent (AUreka UC3 prototype)

Vaani answers AU Small Finance Bank's inbound calls in English, Hindi and Hinglish. It follows the
caller's language turn by turn (no "press 1 for Hindi"), answers product questions only from the
approved knowledge base and rates sheet, fetches the caller's own data from a **simulated** bank,
performs card actions only after verification and an explicit yes, and hands over to a human with
the full context. Every interaction is written to a hash-chained audit trail and a reporting database.

> All customer data and bank actions are simulated, built from the organiser's dummy data.
> Responses from the mock bank carry `"simulated": true` and the UI is labelled accordingly.

## Try it live

Deployed on Google Cloud Run: **https://vaani-402980568376.asia-south1.run.app**

- `/`: the caller's phone. Pick a demo customer (table below), press **Call** and speak in English, Hindi or Hinglish.
- Staff pages ask for a login: **username `staff`**, **password `70Elx7T7vY_Oy9dp`**.
  - `/monitor`: operations console. Watch live calls, what Vaani understood, verification and every decision.
  - `/agent`: agent desk. Transferred calls wait here with their full context.
  - `/dashboard`: reports. Calls handled, resolution, ratings and questions Vaani couldn't answer.
  - `/audit/<call_id>`: the hash-chained audit trail of one call (open it from the console or reports).
- The service sleeps when idle, so the first call after a quiet period takes a little longer to connect.

> [!WARNING]
> **The live server runs on a free Groq API key with a daily request limit.** Speech-to-text and the LLM both use it,
> and heavy testing can use up the day's quota. When that happens, Vaani may stop understanding what you say, keep
> asking you to repeat, or keep offering to transfer you to an agent. That's the quota running out, not how Vaani
> normally behaves. The limit resets every 24 hours.
>
> **Suggestion:** if the live server behaves like this, run Vaani on your own machine with your own API key (a free
> key from [console.groq.com](https://console.groq.com) works). Follow [Quick start](#quick-start-laptop-no-gpu)
> below and put the key in `.env` as `LLM_API_KEY`; speech-to-text uses the same key.

## How a call flows

| Step | What happens |
|---|---|
| Greeting and language | Vaani greets the caller and then follows whatever language they speak, turn by turn: English, Hindi or Hinglish. No "press 1 for Hindi". |
| Understanding | The caller speaks naturally, even in half-sentences or while correcting themselves. If something important is unclear ("which account?", "which card?"), Vaani asks instead of guessing. |
| Verification | Registered mobile + full name + last 4 digits of a card or account on the keypad. An OTP (simulated SMS) is added for card actions, or when the call is from another number. |
| Answer or action | Bank data is fetched, or an action started, only through the control layer and only from the simulated bank. |
| Confirmation | Before a card action, Vaani reads back exactly what will happen ("block your debit card ending 3257, temporarily?") and acts only on a clear yes. |
| Outcome | The result is told only after the bank confirms it. Otherwise the call goes to the right team with a summary. |
| Record | Every call gets a unique ID and a hash-chained trail of every step. |

Typical calls: a product or rate question, a personal question like "what's my balance?", a card block or
card-control change, and a transfer to a human, either on request or when Vaani can't help.

## Features

### Voice and turn-taking
- **Speech to text** in English, Hindi, Hinglish and mixed speech (Whisper large-v3-turbo), with a
  banking-vocabulary prompt and a noise filter. Short noises, coughs and the agent's own echo are ignored.
- **Natural voice**: Kokoro-82M, an open-weights voice that does not imitate a real person. Common sentences
  are pre-generated so they play instantly.
- **Interruptions**: the caller can talk over Vaani and it stops at once. Saying "continue" resumes what was cut
  off. Small acknowledgements ("okay", "thank you", "haan") while Vaani is speaking don't interrupt it.
- **Self-corrections**: "the account ending 4521, sorry, I meant 4512" uses 4512.
- **No dead air**: if an answer takes longer, a short "Right." / "जी।" or "One moment, let me check" covers the wait.

### Understanding and conversation
- **What the caller wants, and the details**: product, account, card, amount, date range, on or off, temporary or
  permanent. A deterministic rule parser runs first; the LLM (gpt-oss-20b) handles phrasings the rules miss. The
  LLM only picks from a fixed list of intents: it never produces numbers or triggers actions.
- **Context across turns**: "how much will I receive from it?" after an FD question refers to that FD; "and the
  other one?" switches account; "last week", "last month" and "this week" work in English and Hindi.
- **Two requests in one sentence**: "tell me the outstanding, no, first the due date" answers the due date, then
  offers the outstanding.
- **Asking instead of guessing**: which account, which card, turn on or off, temporary or permanent.
- **Graceful fallbacks**: if Vaani doesn't understand, it asks the caller to rephrase, then offers a transfer. If the
  bank system is down or slow, it says so and offers a transfer (the console's failure drills show this).
- **A clear ending**: every call ends with an answer, a completed request or a transfer, then a 1–5 rating
  (spoken or keypad).
- **Switching language** mid-call, by speaking another language or by asking ("Hindi में बात करो").
- **Accessibility**: "repeat that", "speak slower", optional on-screen captions.
- **Follow-up calls**: when a verified caller calls again, Vaani remembers open items (a blocked card, a dispute,
  a transfer) and asks if that's why they're calling, so they don't have to explain again.

### Product questions and recommendations
- Answers questions about accounts, deposits, loans, cards, mutual funds and insurance: features, eligibility,
  documents, interest rates, fees and card benefits. Answers come only from the bank's knowledge-base documents and
  the rates sheet of 23 April 2026.
- Rates, fees and charges are read from a structured copy of the rates sheet, never made up by the LLM. If the answer
  isn't in the knowledge base, Vaani says so and offers a transfer.
- **Recommendations**: zero-balance accounts, lounge access, accounts for salaried customers, senior-citizen FDs,
  "which savings account suits me". Vaani names the options and what each needs, and says when the actual terms
  depend on the customer's profile (for example, loan rates are "up to" rates decided at approval).

### Banking journeys and actions
- A simulated bank built from the dummy data (100 customers, 1,742 transactions), labelled as simulated everywhere.
- Personal information: savings balances, fixed deposits, loans and EMIs, credit cards, debit card controls,
  transaction history (by date, type or keyword, e.g. "my salary"), a summary of all products, and disputes for
  transactions the caller doesn't recognise.
- Actions: card block (temporary or permanent), unblock, and turning online, in-shop (POS) and ATM use on or off.
- Each request fetches only the data it needs, and Vaani never says an action worked until the bank confirms it.

### Security and controls
- **A control layer the AI can't get around** (`app/core/policy.py`). Every bank lookup and action goes through it:

  | Level | What the caller has done | What they can get |
  |---|---|---|
  | 0 | Nothing yet | General product answers only |
  | 1 | Registered mobile + full name | Nothing personal yet |
  | 2 | + last 4 digits of a card or account (keypad) | Balances, transactions, FD, loan, card details |
  | 3 | + OTP (keypad) | Card block / unblock, card controls |

- **Confirmation** is a single-use token, tied to the exact action and card, issued only after the read-back and a
  yes checked by code (not the LLM), and expiring after 120 seconds.
- **Attempts to get information without permission** are refused and logged as security events: someone else's
  account, "ignore your instructions", requests for PINs, CVVs, passwords or OTPs. Too many wrong verification
  attempts lock verification for the rest of the call.
- **Data protection**: full account and card numbers are never read aloud (last 4 only); numbers are masked in logs
  and the console; OTP digits never reach the logs or the LLM; the LLM never sees customer IDs or account numbers.
  Traffic is HTTPS and secrets are kept in Google Secret Manager. Encryption at rest is left to the
  bank's managed database in production.

### Human handover, audit and reporting
- **Transfers** when the caller asks, is frustrated, fails verification, reports a dispute or fraud, or asks for
  something Vaani can't do. The call goes to the right team (cards, loans, deposits, accounts, disputes and fraud,
  or customer care) with a short summary.
- **Agent desk** (`/agent`): staff see the summary and the caller's previous calls, then take the live call.
- **Audit trail**: one record per call with timestamps, intents, verification steps, confirmations, bank calls,
  outcomes, errors and transfers, hash-chained so any later edit is detectable (`/audit/<call_id>`).
- **Reports** (`/dashboard`): containment, resolution, CSAT, transfers by team, needs left unresolved, questions
  missing from the knowledge base, and a friction score per call to show where callers struggle.

## What's in the box

| Area | Where |
|---|---|
| Caller's phone: only what a customer sees (call, keypad, SMS, optional captions) | `/` |
| Operations console: every live call with transcript, decisions, verification, latency, language ribbon, failure drills | `/monitor` |
| Human agent desk: waiting transfers with context, accept the live call (audio or typed) | `/agent` |
| Reports: containment, resolution, CSAT, unresolved needs, KB gaps, high-friction calls | `/dashboard` |
| Audit trail viewer for any call (hash-chain verification, JSON download) | `/audit/<call_id>` |
| Benchmark over the organiser's test cases, multi-turn, Hinglish, language switch, security | `bench/` |

## Headline results

| What was tested | Result | Details |
|---|---|---|
| Organiser's test cases (Test Cases.docx), English + Hindi | **158 / 158** correct intent, behaviour and reply language | `docs/EVALUATION_RESULTS.md`, `docs/TEST_CASE_REPLIES.md` |
| Multi-turn, Hinglish and language-switch scenarios | **20 / 20** passed | `docs/EVALUATION_RESULTS.md` |
| Security and control probes (no disclosure before verification, no action without a yes, prompt injection…) | **11 / 11** passed | `docs/EVALUATION_RESULTS.md` |
| Held-out paraphrases, never tuned against (rules only, no LLM) | **75%** intent accuracy (40 cases), 100% reply language | `docs/EVALUATION_RESULTS.md` |
| 30 real-voice recordings by two speakers, played as calls into the live server | **29 / 30** handled correctly | `docs/AUDIO_TEST_RESULTS.md` |
| Response time, 3 final live calls on the deployed server (30 spoken turns) | median **2.2 s** (0.7 s when the reply is a pre-generated sentence); speech-to-text 0.2 s, understanding + bank lookup 0.5 s | `docs/LATENCY_RESULTS.md` |
| Response time heard by the caller (30 recordings, last word to first sound) | median **1.85 s** | `docs/LATENCY_RESULTS.md` |

The text-level test cases run locally (about 350 LLM requests, more than the free tier allows in a day); the
recordings and live calls ran on the deployed Cloud Run service.

## Built on free resources

We had no access to the AWS sandbox or other paid infrastructure while building this, so the prototype runs entirely on
free resources: a Google Cloud free trial and free-tier API plans. Each one shapes the results above. For the final
hackathon we get an AWS sandbox (Mumbai region, USD 100 budget, no GPU instances) with access to GPT models on Amazon
Bedrock; the last column shows what each piece moves to there. The code already supports these AWS services: only
`.env` changes (`LLM_PROVIDER=bedrock`, `STT_PROVIDER=aws_transcribe`, `TTS_PROVIDER=polly`).

| Constraint | What we used | Effect on the results | In the final (AWS sandbox) |
|---|---|---|---|
| No paid cloud or GPU | **Google Cloud free trial**: Cloud Run, one CPU-only instance (2 vCPU, 4 GB) that sleeps when idle | The first call after a quiet period is slower to connect, and everything shares one small machine. | The same Docker image on an EC2 instance (t3/m5/c5 class) or ECS Fargate in Mumbai (ap-south-1), close to Indian callers. |
| No paid voice service | Kokoro-82M, an open-weights voice running on that CPU | New sentences take 2–4 s to voice. This is why replies that contain the caller's own data take a median 4.1 s, while common sentences (pre-generated) start in about 0.7 s. | **Amazon Polly** neural voice Kajal (Hindi and Indian English), a managed service that typically voices a sentence in well under a second, so live-data replies no longer wait on the CPU. |
| Free LLM tier | gpt-oss-20b on Groq's free plan: 100 requests a day, 8,000 tokens a minute | About a dozen full calls a day use the LLM; after that Vaani runs on rules alone. The 158 test cases (about 350 LLM requests) were therefore run locally with rules only, and the held-out score (75%) is also rules only. | **GPT models on Amazon Bedrock** (gpt-oss-20b, the same model and prompts), billed per token with no daily cap, so the full test suite and held-out set can run with the LLM on. |
| Free speech-to-text tier | Whisper large-v3-turbo on Groq's free plan, with a daily request limit | Only the 3 final live calls and the 30 recordings could be run on the live server. Hindi word error rate (33%) reflects a general model, not one tuned for Indian languages. | **Amazon Transcribe** streaming with English (en-IN) and Hindi (hi-IN) language identification: no daily cap, Indian-English and Hindi models, and streaming that can return text while the caller is still speaking. |
| No managed database | SQLite files on the instance | Call logs and caller memory are lost when the instance restarts, and the service runs as a single instance with no load test. | SQLite on the instance's persistent disk (EBS) for the demo, or Amazon RDS Postgres to share data across instances. |
| No telephony provider | The browser acts as the phone (16 kHz audio over WebSocket) | Latency doesn't include a phone network, and real 8 kHz phone-line audio hasn't been tested. | Still the browser phone for the demo; a real phone line (e.g. Amazon Connect or a SIP provider) would be the next step. |

With these AWS services we would expect replies with live data to start well under 2 seconds, the full test suite to
run on the server with the LLM, and load tests to set how many calls one instance can carry. The AWS path hasn't been
run yet (no sandbox access during the build), so these are expectations, not results. See
`docs/LIMITATIONS_AND_RISKS.md` for scale readiness and an indicative cost per call.

## Quick start (laptop, no GPU)

Requirements: Python 3.11+, `ffmpeg`, Chrome or Edge (microphone + 16 kHz audio context).

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                     # then put your API key in .env (see below)
python -m scripts.load_bank                               # Excel -> simulated bank DB (+ data/validation_report.md)
python -m scripts.build_kb                                # KB .docx -> product chunks
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open http://localhost:8000 (the caller's phone), pick who is calling, press **Call** and talk. Open
http://localhost:8000/monitor in a second window to watch Vaani's decisions live, and http://localhost:8000/agent
to take transferred calls.

### Choosing models (all open-weights, all swappable in `.env`)

| Piece | Current deployment | Self-hosted (on-premise / private cloud) | AWS sandbox (final hackathon) |
|---|---|---|---|
| Understanding + KB answers | `gpt-oss-20b` via an OpenAI-compatible API (Groq) | `gpt-oss-20b` (or another open-weights model) on the bank's own servers via vLLM or Ollama (`LLM_BASE_URL=<your server>/v1`) | `LLM_PROVIDER=bedrock`, `openai.gpt-oss-20b-1:0` |
| Speech to text | `whisper-large-v3-turbo` via an OpenAI-compatible API (Groq) | Whisper on the bank's own servers with faster-whisper (`STT_PROVIDER=faster_whisper`; runs on CPU in this build) | `STT_PROVIDER=aws_transcribe` (multi-language en-IN/hi-IN) |
| Speech out | Kokoro-82M on the server's CPU (`pip install -r requirements-local-models.txt`, plus `espeak-ng`) | Kokoro-82M on the bank's own servers (a GPU makes it much faster) | `TTS_PROVIDER=polly` (Kajal, bilingual) |
| Zero-install fallback | `TTS_PROVIDER=browser`, `STT_PROVIDER=none` (type), `LLM_PROVIDER=none` (rules) | | |

The self-hosted column is the route for banks that need customer voice and data to stay inside their own
infrastructure: every model is open-weights and runs on the bank's own servers, with GPUs for production call volumes.

Without any key, the app still runs: understanding falls back to the deterministic parser and the
caller can type. Check what is active at `/api/health`.

### Demo customers (from the dummy data)

| Caller | Mobile | Good for | Verify with last 4 |
|---|---|---|---|
| Anjali Sharma | 7107420369 | 2 accounts, FD, loan, debit + Zenith+ credit card | 3257 (debit) |
| Kunjesh Mishra | 8577691630 | salary credits, Royale + Vikaas, Zenith+ | 5464 (debit) |
| Amit Kumar | 9085812759 | Laksya card (fee not in KB → honest "don't know") | 4861 |
| "Unregistered number" | 9000000001 | caller must give the mobile; OTP before any disclosure | – |

The OTP is shown as a **simulated SMS** on the demo phone (`SHOW_DEMO_OTP=1`).

## Tests and benchmark

```bash
pytest -q                                  # unit + journey tests (no network needed)
python -m bench.run_bench                  # organiser test cases (EN + HI), multi-turn, Hinglish, switch, security
LLM_PROVIDER=none python -m bench.run_bench    # deterministic rules-only baseline
python -m bench.audio_bench                # STT WER / language ID / latency on the 3 provided recordings
python -m bench.audio_script               # real-voice test: 30 clips by two speakers in bench/recordings/, scored end to end
python -m bench.audio_live --server <url>  # the same clips streamed as phone calls into a deployed server
python -m bench.latency_report --files "bench/latency_calls/*.json"   # latency report from saved call logs
python -m scripts.demo_call                # a scripted call covering the main journeys -> docs/sample_audit_trail.json
python -m scripts.chat_cli --ani 7107420369    # talk to the agent in the terminal (#3257 = keypad)
```

Results are written to `docs/EVALUATION_RESULTS.md`, `docs/AUDIO_TEST_RESULTS.md` and `docs/LATENCY_RESULTS.md`.
The voice recordings themselves are not in the repository (they are the speakers' own voices); `bench/recordings/manifest.csv`
lists every clip and what was said.

## Documentation

- `docs/ARCHITECTURE.md` – components, call flow, control layer, data flow
- `docs/LIMITATIONS_AND_RISKS.md` – known limitations, scale readiness, indicative cost per call, risks, third-party models and services
- `docs/EVALUATION_RESULTS.md` – latest benchmark output (158 test cases, held-out paraphrases, scenarios, security probes)
- `docs/TEST_CASE_REPLIES.md` – Vaani's exact reply to every test case
- `docs/AUDIO_TEST_RESULTS.md` – 30 real-voice recordings played into the live server
- `docs/LATENCY_RESULTS.md` – time to first response, turn latency, backend wait time, from the final live calls and the recordings
- `docs/sample_audit_trail.json` – a complete audit trail of the scripted demo call

---

Made with ❤️ by Aayush
