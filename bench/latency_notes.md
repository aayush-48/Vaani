## Reading these numbers

- **Speech-to-text and understanding are fast and steady.** Speech-to-text takes a median of 0.2 s. Understanding with bank lookups takes a median of 0.5 s, and never more than 0.8 s.
- **The time a caller waits depends on whether the first sentence of the reply was pre-generated.**
  - Fixed sentences (greeting, verification steps, the OTP prompt, "anything else?", the rating question) are voiced once when the image is built, and start in **0.2–0.9 s**.
  - Sentences that carry the caller's own balances, dates, names or card numbers have to be voiced live on the server's CPU. The caller hears the first one after a median of **about 4 s** in these calls.
  - While it waits, Vaani plays a short cached acknowledgement ("Right." / "जी।") once the sentence has taken 0.7 s.
- **Live voicing varies a lot:** 1.4 s to 7.7 s in these calls.
  - Hindi sentences are longer, so they take longer to voice.
  - When the caller starts the next question while the last answer is still being voiced, the sentence in progress is finished first. Most turns above 5 s happened that way.
- **What would remove most of the wait:** a GPU, or a hosted voice service, voices a sentence in a few hundred milliseconds. The prototype keeps speech output on its own CPU, so no caller text leaves the deployment for voicing, and that is what this costs.

## How we got here (earlier test calls, not counted above)

Earlier on 19 Dec, nine more real calls were made to earlier builds. They found these problems, which were fixed before the three calls above:

| Found | Fix |
|---|---|
| The first live sentence after a deploy took 7.5 s, because the voice model had never run | The model runs once per language at start-up (2.0–2.8 s), before any call |
| Pinning the voice model to the 2 vCPUs made voicing slower: median 3.9 s, against 2.1–2.2 s on the default 4 threads | Reverted; `TTS_THREADS` is left unset |
| Whisper made up "Thank you" while Vaani was speaking (the caller never said it). It cut answers off, and some turns waited 5–17 s | "Thank you" / "okay" heard during speech is ignored (`backchannel_ignored`); a real request cuts in at once; "continue" resumes |
| The rating was misheard ("for", "Pachi"), and once even transferred the call | One retry asking for the keypad; the rating step is never taken as frustration; Hindi hint for Whisper |

In the three calls above, Whisper made up "Thank you" 6 more times. All six were ignored, and no answer was cut off. Anjali's spoken rating was heard as "FI"; the retry asked for the keypad, and she pressed 5.

## Not measured on the server: the 158 test cases

The organiser's Test Cases.docx (158 typed cases, `docs/EVALUATION_RESULTS.md`) was run locally with the rules parser only. It times understanding, bank lookup and reply text at about 100 ms (p95 about 150 ms), with no speech and no LLM. Running it through the live server would need roughly 350 LLM requests, beyond the free tier's 100 a day. The live server's timings are the three calls above and the 30 recordings below.

Audit logs: the three calls in `bench/latency_calls/`, the recordings run in `bench/latency_calls_audio/`. To regenerate this report: `python -m bench.latency_report --notes bench/latency_notes.md --files "bench/latency_calls/*.json" --recordings "bench/latency_calls_audio/*.json"`.
