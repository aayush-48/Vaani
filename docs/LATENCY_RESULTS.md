# Voice latency results

Measured on real calls to the final Cloud Run deployment (revision vaani-00011, the build used for the final live calls), from the audit trail Vaani writes for every turn. Calls: 3. Spoken turns: 30. Keypad turns: 7.

**Response time** = from the moment the server detects the end of the caller's speech to the first audio of Vaani's reply leaving the server. The server detects the end of speech after 0.7 s of silence (`END_SILENCE_MS`), so what a caller feels from their last word is about **0.7 s more** than these figures, plus a few tens of milliseconds of network each way. The recordings section below also measures it from the caller's side.

| Measure | Median | 90th percentile | Worst |
|---|---|---|---|
| **Response time, spoken turns** | **2241 ms** | 7704 ms | 8891 ms |
| Speech-to-text (Groq Whisper large-v3-turbo) | 202 ms | 264 ms | 307 ms |
| Understanding, bank lookup and answer (LLM + rules + tools) | 490 ms | 608 ms | 784 ms |
| Backend wait: bank lookups (25, simulated bank on the same server) | 0 ms | 0 ms | 0 ms |
| Response time, keypad entries | 16 ms | 3522 ms | 3610 ms |
| Time to first response (call connected to greeting sent) | 2 ms | 2 ms | 2 ms |

Turns answered within 1 second: 11 of 30; within 1.5 seconds: 12 of 30. A short filler ("One moment, let me check") covered the wait on 0 turn(s) where the answer took longer.

Backend wait is near zero because the simulated bank runs on the same server. Every lookup's time is in the audit trail (`system_call` events), a lookup that hangs is cut off after 6 seconds with an offer to retry or transfer, and the console's failure drills can slow the bank down or make it fail to show this. A real core-banking API would add its own response time to the understanding step.

## Where the time goes

| First sentence of the reply | Spoken turns | Median response | Median time to voice it |
|---|---|---|---|
| Pre-generated (common sentence) | 12 | 720 ms | 0 ms |
| Voiced live (contains caller data) | 18 | 4106 ms | 3435 ms |

## By type of turn

| Turn | Turns | Median response | 90th percentile |
|---|---|---|---|
| Personal lookup | 12 | 3885 ms | 8513 ms |
| Keypad entry (last 4 digits, OTP) | 7 | 16 ms | 3522 ms |
| Confirmation or answer to a question | 6 | 762 ms | 1606 ms |
| Public question (rates, products) | 5 | 5392 ms | 6401 ms |
| Verification step (name) | 3 | 219 ms | 229 ms |
| Card action | 3 | 1105 ms | 2209 ms |
| Other (thanks, goodbye, not understood) | 1 | 1997 ms | 1997 ms |

## By language

| Caller's language | Spoken turns | Median response |
|---|---|---|
| en | 19 | 1613 ms |
| hi | 6 | 1798 ms |
| hinglish | 5 | 4340 ms |

## Every turn

| Call | Turn | Caller said | Response | Speech-to-text | Understanding + answer | First sentence voiced |
|---|---|---|---|---|---|---|
| 823A8B | Public question (rates, products) | What is the FD interest rate for senior citizens for one yea | 5392 ms | 232 | 632 ms | 4507 ms |
| 823A8B | Public question (rates, products) | And what about for three years? | 6013 ms | 200 | 586 ms | 5206 ms |
| 823A8B | Personal lookup | What is my account balance? | 859 ms | 307 | 537 ms | pre-generated |
| 823A8B | Verification step (name) | Anjali Sharma | 219 ms | 203 | 9 ms | pre-generated |
| 823A8B | Keypad entry (last 4 digits, OTP) | [keypad] | 2474 ms | - | 6 ms | 2458 ms |
| 823A8B | Personal lookup | Tell me for both of them. | 3018 ms | 205 | 571 ms | 2229 ms |
| 823A8B | Personal lookup | Show me my last 3 transactions. | 2757 ms | 299 | 605 ms | 1843 ms |
| 823A8B | Personal lookup | When is my next loan EMR due? | 8352 ms | 204 | 486 ms | 7631 ms |
| 823A8B | Public question (rates, products) | What documents do I need for a personal loan? | 2561 ms | 200 | 553 ms | 1800 ms |
| 823A8B | Card action | My debit card is missing, please block it. | 2485 ms | 193 | 487 ms | 1795 ms |
| 823A8B | Card action | Temporarily. | 1105 ms | 303 | 784 ms | pre-generated |
| 823A8B | Keypad entry (last 4 digits, OTP) | [keypad] | 16 ms | - | 9 ms | pre-generated |
| 823A8B | Confirmation or answer to a question | Yes. | 1613 ms | 195 | 4 ms | 1410 ms |
| 823A8B | Confirmation or answer to a question | No, thank you so much. | 808 ms | 191 | 603 ms | pre-generated |
| 823A8B | Confirmation or answer to a question | FI | 207 ms | 188 | 9 ms | pre-generated |
| 823A8B | Keypad entry (last 4 digits, OTP) | [keypad] | 10 ms | - | 1 ms | pre-generated |
| 8E5C2A | Personal lookup | मेरा लोन कितना बाकी है? | 756 ms | 214 | 525 ms | pre-generated |
| 8E5C2A | Verification step (name) | Amit Kumar. | 210 ms | 195 | 8 ms | pre-generated |
| 8E5C2A | Keypad entry (last 4 digits, OTP) | [keypad] | 3464 ms | - | 7 ms | 3442 ms |
| 8E5C2A | Personal lookup | EMI कितनी है? | 4065 ms | 200 | 342 ms | 3460 ms |
| 8E5C2A | Personal lookup | Okay now tell me about my credit card outstanding. | 8891 ms | 203 | 384 ms | 8277 ms |
| 8E5C2A | Personal lookup | What is my credit limit? | 4147 ms | 201 | 416 ms | 3516 ms |
| 8E5C2A | Card action | मेरे debit card पर online transactions बन कर दो | 752 ms | 200 | 545 ms | pre-generated |
| 8E5C2A | Keypad entry (last 4 digits, OTP) | [keypad] | 13 ms | - | 5 ms | pre-generated |
| 8E5C2A | Confirmation or answer to a question | हाँ, आगे बढ़ो. | 1598 ms | 202 | 4 ms | 1386 ms |
| 8E5C2A | Personal lookup | Last salary kab aayi tii? | 3705 ms | 205 | 581 ms | 2873 ms |
| 8E5C2A | Public question (rates, products) | Home loan के लिए eligibility क्या है? | 4340 ms | 239 | 665 ms | 3410 ms |
| 8E5C2A | Confirmation or answer to a question | No, no, no. | 715 ms | 198 | 506 ms | pre-generated |
| 8E5C2A | Confirmation or answer to a question | Nahi, syukriya. | 690 ms | 189 | 487 ms | pre-generated |
| 8E5C2A | Keypad entry (last 4 digits, OTP) | [keypad] | 10 ms | - | 1 ms | pre-generated |
| 0A1BE9 | Personal lookup | पिछले आफ्ते मेरे अकाउंट से कितने पैसे कटे थे? | 724 ms | 213 | 494 ms | pre-generated |
| 0A1BE9 | Verification step (name) | Kunjish Mishra. | 231 ms | 191 | 33 ms | pre-generated |
| 0A1BE9 | Keypad entry (last 4 digits, OTP) | [keypad] | 3610 ms | - | 6 ms | 3591 ms |
| 0A1BE9 | Personal lookup | मेरे credit card के due date कब है? | 8531 ms | 260 | 547 ms | 7704 ms |
| 0A1BE9 | Personal lookup | मेरी FD कम मैचर होगी? | 7632 ms | 206 | 397 ms | 7000 ms |
| 0A1BE9 | Public question (rates, products) | Senior citizen के लिए 2 साल की FD का rate क्या है? | 6660 ms | 210 | 365 ms | 6060 ms |
| 0A1BE9 | Other (thanks, goodbye, not understood) | मुझे customer executive से बात कराईए प्लीज | 1997 ms | 198 | 258 ms | 1534 ms |

How it stays fast: the reply is voiced sentence by sentence (the first sentence plays while the rest is generated), common sentences are pre-generated at start-up, the understanding step runs on a small fast model with a strict 8-second limit and a rules fallback, and bank lookups time out after 6 seconds into a retry-or-transfer offer.

## The 30 recordings, played into the same live server

The two speakers' recordings (`bench/recordings/`, sentences from Test Cases.docx) were streamed into the same deployment as a phone call, at real-time speed, by `bench/audio_live.py`. Each test case is one call; the caller's verification was typed and is not counted. Timings are the server's own `latency` events, as above.

| Measure | Median | 90th percentile | Worst |
|---|---|---|---|
| **Response time, spoken turns (18)** | **749 ms** | 4226 ms | 6787 ms |
| Speech-to-text | 210 ms | 225 ms | 307 ms |
| Understanding, bank lookup and answer | 192 ms | 526 ms | 680 ms |
| Reply starting with a pre-generated sentence (11) | 451 ms | 765 ms | 897 ms |
| Reply starting with a live-voiced sentence (7) | 3756 ms | 5630 ms | 6787 ms |
| **Caller's side: last word to first sound, all 30 replies** | **1853 ms** | 2269 ms | 2582 ms |

Server timings exist for 18 of the 30 recordings: the server writes a turn's timing after the whole reply has been voiced, and on single-recording cases the test script ended the call before that. **From the caller's side** (the test laptop: from the last audio frame of the recording to the first sound of Vaani's reply arriving, so including the 0.7 s end-of-speech wait and the network) every recording was measured: median **1853 ms**, 90th percentile 2269 ms, worst 2582 ms (30 replies). That first sound is a short cached "Right." / "जी।" when the answer itself is still being voiced.

| Caller's language | Spoken turns (server timing) | Median response |
|---|---|---|
| en | 10 | 831 ms |
| hi | 5 | 2978 ms |
| hinglish | 3 | 451 ms |

Accuracy for the same run (what was heard, what Vaani replied, pass or fail) is in `docs/AUDIO_TEST_RESULTS.md`.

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
