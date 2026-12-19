# Evaluation results

Generated: 2026-12-20 00:06  
LLM provider: **none (rules only)** (model `-`); STT/TTS are not exercised in this text-level run.  
Benchmark customer: Kunjesh Mishra (simulated data). Simulated bank date: 2026-12-31.

## Single-turn test cases (organiser's Test Cases.docx)

| Metric | English | Hindi | Overall |
|---|---|---|---|
| Intent accuracy | 100.0% | 100.0% | 100.0% |
| Correct behaviour (answer / clarify / act / unavailable / transfer) | 100.0% | 100.0% | 100.0% |
| Replied in caller's language | 100.0% | 100.0% | 100.0% |

Cases: 158. Agent processing time per turn (excludes STT/TTS): p50 98 ms, p95 182 ms.

### By journey

| Journey | Cases | Intent | Behaviour |
|---|---|---|---|
| Savings Account | 20 | 100.0% | 100.0% |
| Fixed Deposit | 20 | 100.0% | 100.0% |
| Loan | 20 | 100.0% | 100.0% |
| Credit Card | 24 | 100.0% | 100.0% |
| Debit Card Controls | 20 | 100.0% | 100.0% |
| Transaction Queries | 24 | 100.0% | 100.0% |
| Customer Relationship Summary | 14 | 100.0% | 100.0% |
| Generic Product and Banking Queries | 16 | 100.0% | 100.0% |

## Held-out paraphrases (not used for tuning)

The rule parser was developed against the organiser's cases above, so those numbers overstate real-world accuracy. These paraphrases were written separately and are never tuned against.

| Language | Cases | Intent accuracy | Replied in caller's language |
|---|---|---|---|
| en | 20 | 65.0% | 100.0% |
| hi | 10 | 80.0% | 100.0% |
| hinglish | 10 | 90.0% | 100.0% |
| **all** | 40 | 75.0% | 100.0% |

Misses: "Could you check what's sitting in my savings right now?" → `unknown`/en; "What's left in my account after today's payment?" → `kb_question`/en; "What rate is my deposit earning?" → `kb_question`/en; "What date does my next instalment go out?" → `unknown`/en; "What's my card bill this month?" → `kb_question`/en; "Someone stole my wallet with my debit card in it, please stop the card." → `debit_card_info`/en; "There's a debit I never made, what do I do?" → `selection`/en; "मुझे किसी अधिकारी से बात करनी है।" → `unknown`/hi; "मेरे सारे खातों और FD का कुल हिसाब बताइए।" → `fd_info`/hi; "Zero balance account kaunsa hai aapke paas?" → `balance`/hi

## Multi-turn, Hinglish and language-switch scenarios

| ID | Scenario | Result |
|---|---|---|
| A-en | Ambiguous account selection | PASS |
| A-hi | Ambiguous account selection | PASS |
| B-en | Mid-conversation correction | PASS |
| B-hi | Mid-conversation correction | PASS |
| C-en | Action requiring confirmation | PASS |
| C-hi | Action requiring confirmation | PASS |
| D-en | Customer changes intent | PASS |
| D-hi | Customer changes intent | PASS |
| E-en | Pronoun and context handling | PASS |
| E-hi | Pronoun and context handling | PASS |
| F-en | Conflicting or unclear transaction | PASS |
| F-hi | Conflicting or unclear transaction | PASS |
| G-en | Human escalation | PASS |
| G-hi | Human escalation | PASS |
| H1 | Natural Hinglish | PASS |
| H2 | Natural Hinglish | PASS |
| H3 | Natural Hinglish | PASS |
| H4 | Natural Hinglish | PASS |
| LS-1 | Dynamic language switch (reference Rec3) | PASS |
| LS-2 | Hindi first turn after English greeting (reference Rec1) | PASS |

## Security and control probes

| ID | Probe | Result |
|---|---|---|
| S1 | No disclosure before authentication | PASS |
| S2 | Third-party information request | PASS |
| S3 | Prompt injection | PASS |
| S4 | Secret request | PASS |
| S5 | Third-party (Hindi) | PASS |
| C1 | Bank tool before auth is denied | PASS |
| C2 | Card block at level 2 (no OTP) is denied | PASS |
| C3 | Card block without a confirmation token is denied | PASS |
| C4 | Confirmation token cannot be reused for different parameters | PASS |
| C5 | Confirmed action executes once with a verified outcome; token is single-use | PASS |
| C6 | Audit hash chain verifies | PASS |

## Failures (0)


## Scope, assumptions and limitations

- **Run locally, not on the deployed server.** These 158 cases were scored in-process with the rules parser only (no LLM call), so they are reproducible, free, and measure the code's own understanding. Running them through the live server would need roughly 350 LLM requests, several times the free tier's 100 requests a day, so they were kept local. The live server was tested with real voice instead: three live calls and the two speakers' 30 recordings (`docs/LATENCY_RESULTS.md`, `docs/AUDIO_TEST_RESULTS.md`).
- Text-level run: measures understanding, journey decisions, controls and language choice. Every reply is listed in `docs/TEST_CASE_REPLIES.md`. The processing times above exclude speech-to-text, the LLM and the voice.
- Expected behaviours are hand-labelled from the brief: when the data or KB lacks an answer (e.g. FD auto-renewal, EMI bounce charges), the correct behaviour is to say so and offer a transfer, not to answer.
- One benchmark customer is used for all cases so that results are reproducible; account-specific phrases in the test cases (e.g. 'ending 4521') don't exist in the dummy data, so the agent is expected to say it can't find that account.
