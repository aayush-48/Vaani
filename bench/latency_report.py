"""Latency report from real voice calls, read from the audit trail Vaani writes for every turn.

  python -m bench.latency_report --server https://<service>.run.app CALL-ID [CALL-ID ...]   # live service (staff login from .env.deploy)
  python -m bench.latency_report --files saved/*.json                                      # calls saved earlier from /api/calls/<id>
  python -m bench.latency_report --local CALL-ID ...                                       # calls in the local data/ops.sqlite

Per spoken turn the server logs a `latency` event: stt_ms (speech-to-text), brain_ms (understanding, bank lookups,
answer), tts_first_ms (synthesising the first sentence; 0 when it was pre-generated) and
end_of_speech_to_first_audio_ms: from end-of-speech detection on the server (0.7 s of silence after the caller stops)
to the first audio of the reply leaving the server. Keypad turns have no speech-to-text. Writes docs/LATENCY_RESULTS.md.
"""
from __future__ import annotations

import argparse
import glob
import json
import sqlite3
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent

KIND = {  # intent -> what the turn had to do
    "kb_question": "Public question (rates, products)",
    "balance": "Personal lookup", "transactions": "Personal lookup", "account_info": "Personal lookup", "fd_info": "Personal lookup",
    "loan_info": "Personal lookup", "cc_info": "Personal lookup", "debit_card_info": "Personal lookup", "relationship_summary": "Personal lookup",
    "card_block": "Card action", "card_unblock": "Card action", "card_controls": "Card action",
}


def _auth() -> tuple[str, str]:
    vals = {}
    for line in (ROOT / ".env.deploy").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            vals[k.strip()] = v.split(" #")[0].strip().strip('"')
    return vals.get("CONSOLE_USER", "staff"), vals["CONSOLE_PASSWORD"]


def load(args) -> dict[str, list[dict]]:
    calls: dict[str, list[dict]] = {}
    if args.server:
        user, pw = _auth()
        for cid in args.ids:
            r = httpx.get(f"{args.server.rstrip('/')}/api/calls/{cid}", auth=(user, pw), timeout=30)
            r.raise_for_status()
            calls[cid] = r.json()["events"]
    for pattern in args.files or []:
        for f in glob.glob(pattern):
            d = json.loads(Path(f).read_text(encoding="utf-8"))
            calls[d.get("call_id") or Path(f).stem] = d["events"]
    if args.local:
        con = sqlite3.connect(ROOT / "data" / "ops.sqlite")
        con.row_factory = sqlite3.Row
        for cid in args.ids:
            calls[cid] = [dict(r) for r in con.execute("SELECT * FROM events WHERE call_id=? ORDER BY id", (cid,))]
    for evs in calls.values():
        for e in evs:
            if isinstance(e.get("payload"), str):
                e["payload"] = json.loads(e["payload"] or "{}")
    return calls


def turns(calls: dict[str, list[dict]]) -> tuple[list[dict], list[float]]:
    rows, greet = [], []
    for cid, evs in calls.items():
        start = next((e for e in evs if e["type"] == "call_started"), None)
        first_agent = next((e for e in evs if e["type"] == "agent_turn"), None)
        if start and first_agent:
            greet.append((datetime.fromisoformat(first_agent["ts"]) - datetime.fromisoformat(start["ts"])).total_seconds() * 1000)
        last_caller, last_intent = None, None
        for e in evs:
            p = e.get("payload") or {}
            if e["type"] == "caller_turn":
                last_caller, last_intent = p, None
            elif e["type"] == "intent":
                last_intent = p.get("intent")
            elif e["type"] == "latency" and last_caller is not None and p.get("end_of_speech_to_first_audio_ms") is not None:
                keypad = bool(last_caller.get("keypad_input"))
                stage = last_caller.get("stage", "")
                kind = ("Keypad entry (last 4 digits, OTP)" if keypad else
                        "Verification step (name)" if stage.startswith("auth") else
                        "Confirmation or answer to a question" if stage in ("confirm", "clarify", "offer", "csat") and last_intent not in KIND else
                        KIND.get(last_intent or "", "Other (thanks, goodbye, not understood)"))
                rows.append({"call": cid, "kind": kind, "lang": last_caller.get("detected_lang") or "-", "keypad": keypad,
                             "e2e": p["end_of_speech_to_first_audio_ms"], "stt": p.get("stt_ms") or 0, "brain": p.get("brain_ms") or 0,
                             "tts": p.get("tts_first_ms") or 0, "filler": bool(p.get("filler")), "text": (last_caller.get("text") or "")[:60]})
                last_caller = None
    return rows, greet


def pct(xs: list[float], q: float) -> int:
    xs = sorted(xs)
    if not xs:
        return 0
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return int(round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo)))


def report(rows: list[dict], greet: list[float], where: str) -> str:
    spoken = [r for r in rows if not r["keypad"]]
    e2e = [r["e2e"] for r in spoken]
    md = ["# Voice latency results", "",
          f"Measured on real calls to {where}, from the audit trail Vaani writes for every turn. "
          f"Calls: {len({r['call'] for r in rows})}. Spoken turns: {len(spoken)}. Keypad turns: {len(rows) - len(spoken)}.", "",
          "**Response time** = from the moment the server detects the end of the caller's speech to the first audio of Vaani's "
          "reply leaving the server. The server detects the end of speech after 0.7 s of silence (`END_SILENCE_MS`), so what a "
          "caller feels from their last word is about **0.7 s more** than these figures, plus a few tens of milliseconds of "
          "network each way. The recordings section below also measures it from the caller's side.", "",
          "| Measure | Median | 90th percentile | Worst |", "|---|---|---|---|",
          f"| **Response time, spoken turns** | **{pct(e2e, .5)} ms** | {pct(e2e, .9)} ms | {max(e2e) if e2e else 0} ms |",
          f"| Speech-to-text (Groq Whisper large-v3-turbo) | {pct([r['stt'] for r in spoken], .5)} ms | {pct([r['stt'] for r in spoken], .9)} ms | {max([r['stt'] for r in spoken] or [0])} ms |",
          f"| Understanding, bank lookup and answer (LLM + rules + tools) | {pct([r['brain'] for r in spoken], .5)} ms | {pct([r['brain'] for r in spoken], .9)} ms | {max([r['brain'] for r in spoken] or [0])} ms |",
          f"| Response time, keypad entries | {pct([r['e2e'] for r in rows if r['keypad']], .5)} ms | {pct([r['e2e'] for r in rows if r['keypad']], .9)} ms | {max([r['e2e'] for r in rows if r['keypad']] or [0])} ms |"]
    if greet:
        md.append(f"| Time to first response (call connected to greeting sent) | {pct(greet, .5)} ms | {pct(greet, .9)} ms | {int(max(greet))} ms |")
    fill = sum(r["filler"] for r in spoken)
    md += ["", f"Turns answered within 1 second: {sum(x <= 1000 for x in e2e)} of {len(e2e)}; within 1.5 seconds: {sum(x <= 1500 for x in e2e)} of {len(e2e)}. "
           f"A short filler (\"One moment, let me check\") covered the wait on {fill} turn(s) where the answer took longer.", "",
           "## Where the time goes", "",
           "| First sentence of the reply | Spoken turns | Median response | Median time to voice it |", "|---|---|---|---|"]
    for label, sel in (("Pre-generated (common sentence)", lambda r: not r["tts"]), ("Voiced live (contains caller data)", lambda r: bool(r["tts"]))):
        xs = [r for r in spoken if sel(r)]
        md.append(f"| {label} | {len(xs)} | {pct([r['e2e'] for r in xs], .5)} ms | {pct([r['tts'] for r in xs], .5) if xs and xs[0]['tts'] else 0} ms |")
    md += ["",
           "## By type of turn", "", "| Turn | Turns | Median response | 90th percentile |", "|---|---|---|---|"]
    kinds = sorted({r["kind"] for r in rows}, key=lambda k: -len([r for r in rows if r["kind"] == k]))
    for k in kinds:
        xs = [r["e2e"] for r in rows if r["kind"] == k]
        md.append(f"| {k} | {len(xs)} | {pct(xs, .5)} ms | {pct(xs, .9)} ms |")
    md += ["", "## By language", "", "| Caller's language | Spoken turns | Median response |", "|---|---|---|"]
    for lang in sorted({r["lang"] for r in spoken}):
        xs = [r["e2e"] for r in spoken if r["lang"] == lang]
        md.append(f"| {lang} | {len(xs)} | {pct(xs, .5)} ms |")
    md += ["", "## Every turn", "", "| Call | Turn | Caller said | Response | Speech-to-text | Understanding + answer | First sentence voiced |",
           "|---|---|---|---|---|---|---|"]
    for r in rows:
        md.append(f"| {r['call'][-6:]} | {r['kind']} | {'[keypad]' if r['keypad'] else r['text'].replace('|', '/')} | {r['e2e']} ms | "
                  f"{r['stt'] or '-'} | {r['brain']} ms | {'pre-generated' if not r['tts'] else str(r['tts']) + ' ms'} |")
    md += ["", "How it stays fast: the reply is voiced sentence by sentence (the first sentence plays while the rest is generated), "
           "common sentences are pre-generated at start-up, the understanding step runs on a small fast model with a strict "
           "8-second limit and a rules fallback, and bank lookups time out after 6 seconds into a retry-or-transfer offer."]
    return "\n".join(md) + "\n"


def recordings_section(rows: list[dict], results_file: Path) -> str:
    """The 30 recordings played into the live server: spoken turns only (the script's typed verification is left out)."""
    spoken = [r for r in rows if not r["keypad"] and r["stt"]]
    e2e = [r["e2e"] for r in spoken]
    laptop = []
    if results_file.exists():
        laptop = [t["first_audio_at_laptop_ms"] for c in json.loads(results_file.read_text(encoding="utf-8"))
                  for t in c["turns"] if t.get("first_audio_at_laptop_ms")]
    pre = [r for r in spoken if not r["tts"]]
    live = [r for r in spoken if r["tts"]]
    md = ["", "## The 30 recordings, played into the same live server", "",
          "The two speakers' recordings (`bench/recordings/`, sentences from Test Cases.docx) were streamed into the same "
          "deployment as a phone call, at real-time speed, by `bench/audio_live.py`. Each test case is one call; the caller's "
          "verification was typed and is not counted. Timings are the server's own `latency` events, as above.", "",
          "| Measure | Median | 90th percentile | Worst |", "|---|---|---|---|",
          f"| **Response time, spoken turns ({len(spoken)})** | **{pct(e2e, .5)} ms** | {pct(e2e, .9)} ms | {max(e2e) if e2e else 0} ms |",
          f"| Speech-to-text | {pct([r['stt'] for r in spoken], .5)} ms | {pct([r['stt'] for r in spoken], .9)} ms | {max([r['stt'] for r in spoken] or [0])} ms |",
          f"| Understanding, bank lookup and answer | {pct([r['brain'] for r in spoken], .5)} ms | {pct([r['brain'] for r in spoken], .9)} ms | {max([r['brain'] for r in spoken] or [0])} ms |",
          f"| Reply starting with a pre-generated sentence ({len(pre)}) | {pct([r['e2e'] for r in pre], .5)} ms | {pct([r['e2e'] for r in pre], .9)} ms | {max([r['e2e'] for r in pre] or [0])} ms |",
          f"| Reply starting with a live-voiced sentence ({len(live)}) | {pct([r['e2e'] for r in live], .5)} ms | {pct([r['e2e'] for r in live], .9)} ms | {max([r['e2e'] for r in live] or [0])} ms |"]
    if laptop:
        md.append(f"| **Caller's side: last word to first sound, all {len(laptop)} replies** | **{pct(laptop, .5)} ms** | {pct(laptop, .9)} ms | {max(laptop)} ms |")
    md += ["", f"Server timings exist for {len(spoken)} of the 30 recordings: the server writes a turn's timing after the whole "
           "reply has been voiced, and on single-recording cases the test script ended the call before that. "
           f"**From the caller's side** (the test laptop: from the last audio frame of the recording to the first sound of "
           f"Vaani's reply arriving, so including the 0.7 s end-of-speech wait and the network) every recording was measured: "
           f"median **{pct(laptop, .5)} ms**, 90th percentile {pct(laptop, .9)} ms, worst {max(laptop) if laptop else 0} ms "
           f"({len(laptop)} replies). That first sound is a short cached \"Right.\" / \"जी।\" when the answer itself is still being voiced.",
           "", "| Caller's language | Spoken turns (server timing) | Median response |", "|---|---|---|"]
    for lang in sorted({r["lang"] for r in spoken}):
        xs = [r["e2e"] for r in spoken if r["lang"] == lang]
        md.append(f"| {lang} | {len(xs)} | {pct(xs, .5)} ms |")
    md += ["", "Accuracy for the same run (what was heard, what Vaani replied, pass or fail) is in `docs/AUDIO_TEST_RESULTS.md`."]
    return "\n".join(md) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--server")
    ap.add_argument("--files", nargs="*")
    ap.add_argument("--local", action="store_true")
    ap.add_argument("--notes", help="markdown file appended to the report (findings and changes)")
    ap.add_argument("--recordings", help="glob of the recordings run's call logs (bench/latency_calls_audio/*.json)")
    ap.add_argument("--where", default="the Cloud Run deployment (asia-south1, 2 vCPU, Kokoro TTS)")
    a = ap.parse_args()
    calls = load(a)
    rows, greet = turns(calls)
    out = report(rows, greet, a.where)
    bank = [e["payload"]["latency_ms"] for evs in calls.values() for e in evs
            if e.get("type") == "system_call" and isinstance(e.get("payload"), dict) and e["payload"].get("latency_ms") is not None]
    if bank:   # backend wait: the bank lookups themselves, shown on their own (they are inside "understanding" above)
        anchor = "| Response time, keypad entries |"
        out = out.replace(anchor, f"| Backend wait: bank lookups ({len(bank)}, simulated bank on the same server) | "
                                  f"{pct(bank, .5)} ms | {pct(bank, .9)} ms | {max(bank)} ms |\n" + anchor, 1)
        out = out.replace("\n## Where the time goes",
                          "\nBackend wait is near zero because the simulated bank runs on the same server. Every lookup's time is in the "
                          "audit trail (`system_call` events), a lookup that hangs is cut off after 6 seconds with an offer to retry or "
                          "transfer, and the console's failure drills can slow the bank down or make it fail to show this. A real core-banking "
                          "API would add its own response time to the understanding step.\n\n## Where the time goes", 1)
    if a.recordings:
        rec = argparse.Namespace(server=None, ids=[], files=[a.recordings], local=False)
        rrows, _ = turns(load(rec))
        out += recordings_section(rrows, ROOT / "bench" / "audio_live_results.json")
    if a.notes:
        out += "\n" + Path(a.notes).read_text(encoding="utf-8")
    (ROOT / "docs" / "LATENCY_RESULTS.md").write_text(out, encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
