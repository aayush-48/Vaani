# Architecture

```mermaid
flowchart LR
  subgraph Browser
    P[Caller softphone<br/>mic 16 kHz PCM, keypad, speaker]
    A[Agent desk]
    D[Reports / audit viewer]
  end
  subgraph Server[FastAPI app]
    WS[Call session<br/>VAD · barge-in · fillers]
    STT[STT provider]
    LID[Per-turn language ID<br/>+ reply-language policy]
    NLU[Understanding<br/>LLM JSON + rule parser]
    DM[Dialogue manager<br/>answer / clarify / confirm / act / transfer]
    POL[Control layer<br/>auth levels · confirmation tokens · tool allow-list]
    KB[KB answering<br/>rate tools · BM25 · grounded LLM · numeric check]
    TPL[Templates EN/HI<br/>+ Indian number speech]
    TTS[TTS provider]
    AUD[(Audit + reporting DB<br/>hash-chained events,<br/>calls, handoffs, caller memory)]
  end
  BANK[(Simulated core bank<br/>from dummy-data Excel)]
  P <-->|WebSocket audio + events| WS
  WS --> STT --> LID --> NLU --> DM
  DM --> POL --> BANK
  DM --> KB
  DM --> TPL --> TTS --> WS
  DM --> AUD
  POL --> AUD
  A <-->|handoff context + live audio bridge| WS
  D --> AUD
```

## One caller turn

1. **Audio in.** The browser streams 20 ms PCM frames. WebRTC VAD finds the end of the caller's
   utterance (700 ms of silence, configurable). If the caller starts speaking while Vaani is talking,
   playback stops at once (**barge-in**) and the pending speech is cancelled.
2. **Speech to text** with no forced language. The provider returns the detected language.
3. **Language ID per turn** combines the STT hint with the transcript (Devanagari share, romanised-Hindi
   function words). The reply language follows the caller with hysteresis: a clear Hindi turn switches to
   Hindi, Hinglish with English loanwords stays in Hindi, a one-word "OK" never flips it, and "Hindi mein
   baat karo" locks it. This reproduces the reference recording Rec3.
4. **Understanding.** The LLM returns JSON over an allow-listed set of intents and entities. Its output is
   validated; numbers (last-4, amounts, dates) are re-derived by code from the raw words. If the LLM is
   missing, slow or invalid, the deterministic parser takes over (also used for constrained inputs:
   yes/no, digits, names).
5. **Dialogue manager** decides what to do: answer, ask which account/card/mode, start verification,
   ask for confirmation, act, or transfer. Context carries across turns ("how much will I receive from
   *it*?"), corrections ("4521, sorry, 4512") and intent changes ("actually, first tell me the due date",
   with the first request offered afterwards).
6. **Control layer** (`app/core/policy.py`) executes every bank call. The LLM never sees the CIF, full
   numbers or credentials and cannot call tools.
7. **Answer text** comes from reviewed templates (English and Hindi) with amounts formatted by code;
   KB answers come from tools over the rates sheet or from an LLM answer restricted to retrieved KB text.
8. **Speech out**, sentence by sentence (first audio leaves before the whole reply is synthesised).
   Amounts are spoken the Indian way ("do lakh chhiyalis hazaar…"). If the brain takes longer than
   900 ms, a short filler ("एक सेकंड, मैं चेक कर रही हूँ") plays.
9. **Audit**: each step above is an event in a per-call hash chain.

## Control layer

| Level | How it's reached | Allows |
|---|---|---|
| 0 Anonymous | – | Knowledge-base answers only |
| 1 Identified | registered mobile (caller ID or spoken/typed) + name match | nothing personal yet |
| 2 Verified | + last 4 digits of any card or account they hold, on the keypad | balances, FDs, loans, cards, transactions, summary |
| 3 Step-up | + one-time password typed on the keypad (simulated SMS) | card block / unblock / debit-card controls |

- If the call is **not** from the registered number, level 2 also requires the OTP.
- Three failed attempts at any factor lock verification for the call and offer a transfer.
- State-changing tools need a **confirmation token**: issued after Vaani reads the action back, confirmed
  only by a deterministic yes/no parse (or keypad 1/2), single-use, bound to the exact parameters, valid
  120 s. "Wait, which card?" re-reads the action; anything else cancels.
- Success is announced only from the bank's verified post-action state; on failure nothing is claimed.
- OTPs and keypad digits are never logged, never sent to the LLM and never stored in transcripts; an
  OTP spoken aloud is refused and redacted.

## Data protection

- Data minimisation: tools return only what the journey needs; last-4 only, never full numbers.
- Audit records store outcomes and counts, not balances or transaction lists.
- Caller memory (for follow-up calls) stores a structured summary and open items, not transcripts, and is
  used only after verification.
- Demo-control endpoints can be protected with `ADMIN_KEY`.

## Caller continuity (follow-up calls)

At the end of a verified call, Vaani stores open items (e.g. a temporarily blocked card, an escalation, a
dispute). When the same customer calls again and is verified, Vaani says *"I can see you called on 31
December about temporarily blocking your debit card ending 3257. Are you calling about that?"*. A yes
goes straight to the next step (e.g. unblock), so the caller doesn't repeat the story. The agent desk shows
previous calls for every transfer.

## Reporting database

`data/ops.sqlite` (swap for RDS Postgres): `calls` (one row per interaction with outcome, languages,
switches, escalation, latency, CSAT, unresolved need), `events` (hash-chained audit), `handoffs`
(context cards), `caller_memory`. `/api/analytics` derives containment, resolution, CSAT, escalations by
team, unresolved needs, questions missing from the KB, and a friction score per call.
