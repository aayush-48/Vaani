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
- **Single process.** Sessions live in memory; horizontal scaling needs a shared session/handoff store and
  a media server (e.g. LiveKit) for many concurrent calls.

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
