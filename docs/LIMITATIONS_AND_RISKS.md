# Known limitations, risks and third-party components

## Limitations

- **Understanding without an LLM generalises poorly.** The rule parser scores 100% on the organiser's
  test cases because it was developed against them, but only about two-thirds (67.5%) on 40 held-out paraphrases
  (see `docs/EVALUATION_RESULTS.md`). Run with the LLM enabled for real calls, and re-run the benchmark
  with it before quoting accuracy.
- **Real-voice evidence is small.** 30 clips from two speakers, all in one ordinary room
  (`docs/AUDIO_TEST_RESULTS.md`): 97% handled correctly, word error rate 3% English and 34% Hindi (mostly
  spelling and script differences). Background noise and other accents were not measured; Whisper sometimes
  writes Hindi speech in Urdu script, which the LLM still understands but which looks odd in transcripts.
  The three organiser recordings mix both speakers, so `bench/audio_bench.py` WER on them is whole-call and approximate.
- **Latency figures in the text benchmark exclude STT and TTS.** Real end-to-end turn latency (caller stops
  speaking → first audio) is shown per turn in the operations console (`/monitor`) and logged as `latency` events; it depends
  on the providers and network.
- **No real telephony.** The "phone" is a browser softphone with a selectable caller ID (simulated ANI).
  A SIP/PSTN gateway would replace it; the WebSocket protocol stays the same.
- **Languages:** English, Hindi and Hinglish are implemented and tested. Templates are English/Hindi;
  other Indian languages would need templates and an STT/TTS that supports them.
- **Hindi output with Kokoro:** acronyms are respelled in Devanagari for the Hindi voice; mixed-script
  pronunciation is better with Polly Kajal, which is natively bilingual.
- **Browser audio:** a single 16 kHz AudioContext is used; Chrome/Edge are supported, Firefox may not allow
  mixing a 16 kHz context with the microphone. Use a headset in a noisy hall; echo cancellation is the
  browser's.
- **Card status and transactions are simulated.** Blocks and control changes persist only in the
  simulated DB and can be reset from the operations console.
- **Hindi fallback answers:** without an LLM, some knowledge-base answers (product benefits) are read from
  the English KB text with a Hindi preface.
- **Data at rest is not encrypted by the app.** The simulated bank, audit log and caller memory are local
  SQLite files. Traffic is HTTPS on Cloud Run, secrets are in Secret Manager, numbers are masked in logs and the
  console, and OTP digits never reach logs or the LLM. A bank deployment would use an encrypted managed database
  and key management.
- **Single instance.** Sessions live in memory and the deployment runs one instance; see "Scale readiness" below.

## Scale readiness

**What is in place now**
- Cloud Run, 1 instance (2 vCPU, 4 GiB), up to 40 calls per instance, with session affinity so a call stays on one
  instance. It sleeps when idle (min-instances 0) and can be kept warm (`deploy/cloudrun.sh warm`).
- Each call is independent: its state lives in its own session, and the bank, policy and audit code are shared
  without cross-talk (tested: parallel calls stay separate and a card is blocked once, `tests/test_resilience.py`).
- Every provider (speech-to-text, LLM, voice) is swappable in `.env`, so heavier load can move to a paid or
  self-hosted service without code changes.

**What limits it today**
- **No load test yet.** How many simultaneous calls one instance carries hasn't been measured. Voicing replies on
  the CPU (2–4 s per new sentence) is the likely limit, probably a handful of calls at once, not 40.
- **Local SQLite per instance.** Call logs, the audit trail and caller memory live on the instance, so they are not
  shared between instances and are lost when an instance restarts.
- **Free-tier API limits.** The Groq free tier allows 100 LLM requests a day, about a dozen calls. When it runs
  out, Vaani keeps working on the rules alone, with lower understanding.

**What would change for many calls**
1. Move the reporting database and caller memory to a managed database (Postgres, e.g. Cloud SQL or RDS) and
   in-flight handoffs to a shared store (e.g. Redis), then allow more instances.
2. Voice replies on a GPU or with a streaming voice service, which removes the main latency and capacity limit.
3. Use a paid speech-to-text and LLM tier (or self-host them) with rate limits sized to call volume.
4. Connect to telephony through a media server or SIP gateway (e.g. LiveKit) instead of the browser phone.
5. Load-test with recorded calls (`bench/audio_live.py` already streams recordings as calls) and set the
   per-instance call limit from the result.

## Indicative cost

Estimated from the 3 final live calls (average 4.6 minutes, about 8 LLM requests with about 10,800 tokens in
and 540 out, and about 16 speech-to-text requests per call) and public list prices in USD. Prices change; check
them before budgeting.

| Part | Price used | Per call |
|---|---|---|
| Understanding (gpt-oss-20b on Groq) | $0.075 per million tokens in, $0.30 out (some sources list $0.17 / $0.36) | about $0.001–0.002 |
| Speech to text (Whisper large-v3-turbo on Groq) | $0.04 per audio hour, billed at least 10 s per request | about $0.002 |
| Voice (Kokoro on the same server) | no API cost; included in the server below | – |
| Server (Cloud Run, 2 vCPU + 4 GiB, CPU always allocated) | about $0.000018 per vCPU-second and $0.000002 per GiB-second (Tier 1 list price) ≈ $0.16 an hour | $0.003 (4 calls sharing an instance) to $0.012 (one call alone) |
| **Total** | | **about $0.007–0.016 per call, roughly ₹0.6–1.4** |

- **Per 10,000 calls a month:** about $70–160 in usage.
- **Keeping one instance always on** (no cold start): about $115 a month on its own, before any calls.
- **In sleep mode** (current setting) the server costs only while calls are running.
- Not included: telephony (per-minute carrier charges), a managed database, monitoring and staff time.

## Risks and mitigations

| Risk | Mitigation in this prototype |
|---|---|
| LLM invents a rate or fee | rate/fee answers come from deterministic tools; LLM answers must pass a numeric grounding check against the retrieved text or are discarded |
| LLM triggers an action | the LLM only classifies; actions need auth level 3 + a single-use confirmation token bound to the parameters, confirmed by a deterministic yes |
| Prompt injection / social engineering | injection and third-party requests refused and logged; KB text is passed as data with an instruction to ignore embedded instructions |
| Credential exposure | OTP only via keypad; spoken OTPs refused and redacted; secrets never logged; PIN/CVV/password never requested |
| Wrong person on a shared phone | caller ID alone never unlocks data; name + last-4 required; OTP required when the number doesn't match |
| Bank system hangs | lookups time out after 6 s (`BANK_TIMEOUT_S`) into "I won't guess: retry or connect you?"; a filler plays while waiting |
| Backend failure mid-action | nothing is claimed without a verified post-state; the caller is offered retry or transfer |
| Audit tampering | per-call SHA-256 hash chain, verified in the audit viewer |
| Over-retention | caller memory stores structured summaries and open items, not transcripts |

## Third-party models, services and datasets (disclosure)

| Component | Licence / provider | Used for |
|---|---|---|
| gpt-oss-20b (OpenAI open-weights) | Apache 2.0; served via an OpenAI-compatible API (e.g. Groq) or Amazon Bedrock | understanding, grounded KB phrasing |
| Whisper large-v3-turbo (OpenAI open-weights) | MIT; served via an OpenAI-compatible API, or faster-whisper locally | speech to text |
| Kokoro-82M (hexgrad) | Apache 2.0 | speech synthesis on CPU |
| Amazon Transcribe, Amazon Polly (Kajal), Amazon Bedrock | AWS managed services | sandbox deployment |
| WebRTC VAD (webrtcvad-wheels) | BSD-style | voice activity detection |
| rank_bm25, FastAPI, Uvicorn, httpx, openpyxl, python-docx, NumPy | open source | retrieval, server, data loading |
| IBM Plex Sans / Plex Sans Devanagari (Google Fonts) | SIL OFL | UI typography |
| AU Bank dummy data, KB documents, rates sheet, test cases, recordings | provided by the organisers | simulated bank, KB, benchmark |

Model behaviour depends on the provider's current versions; confirm availability and terms before use.
