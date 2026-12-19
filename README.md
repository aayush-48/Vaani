# Vaani – multilingual inbound voice agent (AUreka UC3 prototype)

Vaani answers AU Small Finance Bank's inbound calls in English, Hindi and Hinglish. It follows the
caller's language turn by turn (no "press 1 for Hindi"), answers product questions only from the
approved knowledge base and rates sheet, fetches the caller's own data from a **simulated** bank,
performs card actions only after verification and an explicit yes, and hands over to a human with
the full context. Every interaction is written to a hash-chained audit trail and a reporting database.

> All customer data and bank actions are simulated, built from the organiser's dummy data.
> Responses from the mock bank carry `"simulated": true` and the UI is labelled accordingly.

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

| Piece | Laptop default | Fully local option | AWS sandbox (final day) |
|---|---|---|---|
| Understanding + KB answers | `gpt-oss-20b` via an OpenAI-compatible API (e.g. Groq) | Ollama/vLLM (`LLM_BASE_URL=http://localhost:11434/v1`) | `LLM_PROVIDER=bedrock`, `openai.gpt-oss-20b-1:0` |
| Speech to text | `whisper-large-v3-turbo` via OpenAI-compatible API | `STT_PROVIDER=faster_whisper` (CPU, `small`) | `STT_PROVIDER=aws_transcribe` (multi-language en-IN/hi-IN) |
| Speech out | Kokoro-82M on CPU (`pip install -r requirements-local-models.txt`, plus `espeak-ng`) | same | `TTS_PROVIDER=polly` (Kajal, bilingual) |
| Zero-install fallback | `TTS_PROVIDER=browser`, `STT_PROVIDER=none` (type), `LLM_PROVIDER=none` (rules) | | |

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
python -m scripts.demo_call                # the 4 required journeys in one call -> docs/sample_audit_trail.json
python -m scripts.chat_cli --ani 7107420369    # talk to the agent in the terminal (#3257 = keypad)
```

Results are written to `docs/EVALUATION_RESULTS.md`.

## Documentation

- `docs/ARCHITECTURE.md` – components, call flow, control layer, data flow
- `docs/LIMITATIONS_AND_RISKS.md` – known limitations, risks, third-party models and services
- `docs/EVALUATION_RESULTS.md` – latest benchmark output (158 test cases, held-out paraphrases, scenarios, security probes)
- `docs/TEST_CASE_REPLIES.md` – Vaani's exact reply to every test case
- `docs/AUDIO_TEST_RESULTS.md` – 30 real-voice recordings played into the live server
- `docs/LATENCY_RESULTS.md` – response times from the final live calls and the recordings
- `docs/sample_audit_trail.json` – a complete audit trail of the scripted demo call

---

Made with ❤️ by Aayush
