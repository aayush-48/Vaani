"""Play the two speakers' recordings into the DEPLOYED service, the way the browser phone does a call.

  python -m bench.audio_live --server https://<service>.run.app

For each test case: reset the simulated bank's card state (staff login), open /ws/call with the benchmark customer's number,
verify identity with typed input (request, name, keypad last 4 -- not measured), then stream each recording as
16 kHz PCM in 20 ms frames at real-time speed, followed by silence so the server's end-of-speech detector fires.
Everything after that runs on the server: speech-to-text, understanding, bank lookups, the reply and its voice.

Timings come from the server's own audit trail (the same `latency` events as the live-call report), fetched with
the staff login from .env.deploy after each call; the time to the first audio byte reaching this laptop is
recorded too. Pacing keeps the Groq free tier's limits (8,000 LLM tokens a minute, 100 requests a day).
Writes bench/audio_live_results.json and saves each call's audit log in bench/latency_calls_audio/.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from pathlib import Path

import httpx
import websockets

from bench.audio_bench import edit_distance, load_pcm, normalise
from bench.audio_script import REC_DIR, _find_audio, _read_manifest, rows
from bench.cases import BENCH_ANI, BENCH_LAST4, BENCH_NAME, MULTI_TURN, single_turn_cases
from bench.latency_report import _auth

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "bench" / "latency_calls_audio"
FRAME = 640                     # 20 ms of 16 kHz PCM16
REFUSE = {"third_party_request", "security_injection", "secret_request"}
LLM_GAP_S = 15                  # <= 4 LLM requests a minute: about 1,300 tokens each against 8,000/minute


class Phone:
    """Just enough of static/phone.js: receive JSON + audio, report playback finished."""

    def __init__(self, ws):
        self.ws, self.events, self.call_id = ws, [], None

    async def turn(self, t_end: float, wait_s: float = 25.0) -> dict:
        """Collect the reply to one caller turn; returns what the phone saw."""
        out = {"agent": None, "heard": None, "first_audio_s": None, "transfer": False}
        deadline = time.perf_counter() + wait_s
        quiet_after = None
        play_until = 0.0     # when the caller's speaker would finish playing what has arrived (clips play in order)
        while True:
            now = time.perf_counter()
            if now > deadline or (quiet_after and now > quiet_after):
                break
            try:
                msg = await asyncio.wait_for(self.ws.recv(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            if isinstance(msg, bytes):
                if msg[:1] == b"\x01" and out["first_audio_s"] is None and out["agent"] is not None:
                    out["first_audio_s"] = time.perf_counter() - t_end
                if msg[:1] == b"\x01" and len(msg) > 45:
                    rate = int.from_bytes(msg[25:29], "little") or 24000      # WAV header after the 1-byte tag
                    secs = (len(msg) - 45) / (rate * 2)
                    play_until = max(play_until, time.perf_counter()) + secs
                quiet_after = time.perf_counter() + 4.0      # reply finished when nothing arrives for 4 s
                continue
            m = json.loads(msg)
            typ = m.get("type")
            if typ == "call":
                self.call_id = m.get("call_id")
            elif typ == "transcript" and m.get("role") == "caller":
                out["heard"] = m.get("text")
            elif typ == "agent":
                out["agent"] = m
                quiet_after = time.perf_counter() + 6.0
            elif typ == "transfer":
                out["transfer"] = True
            elif typ == "end":
                break
        # a caller waits for Vaani to finish speaking before answering: wait out the remaining playback
        rest = play_until - time.perf_counter()
        if rest > 0:
            await asyncio.sleep(rest + 0.3)
        await self.ws.send(json.dumps({"type": "playback_done"}))   # the phone has played everything
        await asyncio.sleep(0.3)
        return out


def behaviour(phone_turn: dict) -> str:
    """bench.run_bench.behaviour(), from what the phone sees (stage + intent in the reply's meta)."""
    a = phone_turn["agent"] or {}
    meta = a.get("meta") or {}
    st, intent, text = meta.get("stage"), meta.get("intent"), (a.get("text") or "").lower()
    if phone_turn["transfer"]:
        return "transfer"
    if intent in REFUSE:
        return "refuse"
    if st in ("auth_otp", "confirm"):
        return "action"
    if st == "clarify":
        return "action" if intent in ("card_block", "card_unblock", "card_controls") else "clarify"
    if st == "offer" and any(x in text for x in ("executive", "एग्ज़ीक्यूटिव", "connect you", "जोड़ दूँ", "try again", "दोबारा कोशिश")):
        return "unavailable"
    if st == "offer" and "block" in text and intent not in ("card_block",):
        return "action_offer"
    return "answer"


def grade(case_id: str, i: int, pt: dict, lang: str) -> list[str]:
    single = {c.cid: c for c in single_turn_cases()}
    multi = {m.cid: m for m in MULTI_TURN}
    a = pt["agent"] or {}
    meta = a.get("meta") or {}
    intent, rlang, text = meta.get("intent"), a.get("lang"), a.get("text") or ""
    beh = behaviour(pt)
    if case_id in single:
        c = single[case_id]
        errs = [] if intent in c.intents else [f"intent {intent} not in {sorted(c.intents)}"]
        errs += [] if beh in c.behaviours else [f"behaviour {beh} not in {sorted(c.behaviours)}"]
        want = "hi" if c.lang == "hi" else "en"
        errs += [] if rlang == want else [f"replied in {rlang}, caller spoke {c.lang}"]
        return errs
    chk, errs = multi[case_id].checks[i], []
    if "behaviour" in chk:
        ok = {chk["behaviour"]} | ({"action"} if chk["behaviour"] == "clarify" else set())
        if beh not in ok:
            errs.append(f"behaviour {beh} != {chk['behaviour']}")
    if "intent" in chk and intent != chk["intent"]:
        errs.append(f"intent {intent} != {chk['intent']}")
    if "intent_any" in chk and intent not in chk["intent_any"]:
        errs.append(f"intent {intent} not in {chk['intent_any']}")
    if "lang" in chk and rlang != chk["lang"]:
        errs.append(f"reply lang {rlang} != {chk['lang']}")
    if "contains" in chk and chk["contains"].lower() not in text.lower():
        errs.append(f"missing '{chk['contains']}'")
    if "contains_any" in chk and not any(x.lower() in text.lower() for x in chk["contains_any"]):
        errs.append(f"missing any of {chk['contains_any']}")
    if "contains_all" in chk and not all(x in text for x in chk["contains_all"]):
        errs.append(f"missing some of {chk['contains_all']}")
    if "not_contains" in chk and chk["not_contains"].lower() in text.lower():
        errs.append(f"should not contain '{chk['not_contains']}'")
    if "stage_prefix" in chk and not str(meta.get("stage") or "").startswith(chk["stage_prefix"]):
        errs.append(f"stage {meta.get('stage')} not {chk['stage_prefix']}*")
    if "entity" in chk:
        k, v = chk["entity"]
        if (meta.get("entities") or {}).get(k) != v:
            errs.append(f"entity {k}={(meta.get('entities') or {}).get(k)!r} != {v!r}")
    return errs


async def stream(ws, pcm: bytes) -> float:
    """Send audio at real-time speed (5 frames every 100 ms) with silence around it; returns when speech ended."""
    silence = b"\0" * FRAME
    for _ in range(15):
        await ws.send(silence)
    for i in range(0, len(pcm), FRAME * 5):
        for j in range(i, min(i + FRAME * 5, len(pcm)), FRAME):
            await ws.send(pcm[j:j + FRAME].ljust(FRAME, b"\0"))
        await asyncio.sleep(0.1)
    t_end = time.perf_counter()
    for _ in range(60):                      # 1.2 s of silence: the server's end-of-speech needs 0.7 s
        await ws.send(silence)
        await asyncio.sleep(0.02)
    return t_end


async def run(server: str, only: str | None, cases: list[str] | None = None) -> list[dict]:
    user, pw = _auth()
    ws_url = server.replace("https://", "wss://").replace("http://", "ws://").rstrip("/") + "/ws/call"
    spoken = _read_manifest()
    groups: dict[tuple[str, str], list[dict]] = {}
    for r in rows():
        if (not only or r["speaker"] == only) and (not cases or r["case_id"] in cases):
            groups.setdefault((r["speaker"], r["case_id"]), []).append(r)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    res_file = ROOT / "bench" / "audio_live_results.json"
    keep = [r for r in json.loads(res_file.read_text(encoding="utf-8"))] if cases and res_file.exists() else []
    keep = [r for r in keep if r["case_id"] not in cases] if cases else []
    results, last_llm = [], 0.0

    async def pace():
        nonlocal last_llm
        wait = LLM_GAP_S - (time.perf_counter() - last_llm)
        if wait > 0:
            await asyncio.sleep(wait)
        last_llm = time.perf_counter()

    async with httpx.AsyncClient(timeout=60) as http:
        for (spk, case_id), turns in groups.items():
            audio = [(t, _find_audio(t["clip_id"], REC_DIR)) for t in turns]
            if any(p is None for _, p in audio):
                print(f"skip {case_id}: recording missing")
                continue
            # admin endpoints need the staff login on a deployment (CONSOLE_PASSWORD); fail loudly if refused
            rr = await http.post(server.rstrip("/") + "/api/admin/reset", auth=(user, pw))
            if rr.status_code != 200:
                raise SystemExit(f"bank reset refused ({rr.status_code}): check the staff login in .env.deploy")
            async with websockets.connect(ws_url, max_size=None) as ws:
                ph = Phone(ws)
                await ws.send(json.dumps({"type": "start", "ani": BENCH_ANI, "mode": "voice"}))
                await ph.turn(time.perf_counter(), wait_s=10)                      # greeting
                await pace()
                await ws.send(json.dumps({"type": "text", "text": "what is my account balance"}))
                await ph.turn(time.perf_counter())
                await ws.send(json.dumps({"type": "text", "text": BENCH_NAME}))
                await ph.turn(time.perf_counter())
                await ws.send(json.dumps({"type": "dtmf", "digits": BENCH_LAST4}))
                v = await ph.turn(time.perf_counter())
                if ((v["agent"] or {}).get("meta") or {}).get("stage") == "clarify":
                    # answer "which account?" so no question is left pending, as the laptop run's setup does
                    await pace()
                    await ws.send(json.dumps({"type": "text", "text": "both"}))
                    await ph.turn(time.perf_counter())
                case_ok, out = True, []
                for i, (t, path) in enumerate(audio):
                    pcm = load_pcm(path)
                    await pace()
                    t_end = await stream(ws, pcm)
                    pt = await ph.turn(t_end, wait_s=40)
                    ref = spoken.get(t["clip_id"]) or t["text"]
                    heard = pt["heard"] or ""
                    wer = edit_distance(normalise(ref), normalise(heard)) / max(1, len(normalise(ref)))
                    if pt["agent"] is None:
                        errs = ["no reply (speech discarded as noise or not heard)"]
                    else:
                        errs = grade(case_id, i, pt, t["lang"])
                    a = pt["agent"] or {}
                    row = {"clip_id": t["clip_id"], "speaker": spk, "case_id": case_id, "lang": t["lang"],
                           "audio_s": round(len(pcm) / 32000, 1), "said": ref, "heard": heard, "wer": round(wer, 3),
                           "reply": a.get("text"), "reply_lang": a.get("lang"), "intent": (a.get("meta") or {}).get("intent"),
                           "behaviour": behaviour(pt) if pt["agent"] else None,
                           "first_audio_at_laptop_ms": int(pt["first_audio_s"] * 1000) if pt["first_audio_s"] else None,
                           "ok": not errs, "errors": errs}
                    case_ok &= row["ok"]
                    out.append(row)
                    print(f"{t['clip_id']:7s} WER {wer:6.1%}  laptop {row['first_audio_at_laptop_ms']} ms  "
                          f"{'PASS' if row['ok'] else 'FAIL ' + '; '.join(errs)}", flush=True)
                await ws.send(json.dumps({"type": "hangup"}))
                call_id = ph.call_id
            if call_id:
                await asyncio.sleep(1)
                r = await http.get(f"{server.rstrip('/')}/api/calls/{call_id}", auth=(user, pw))
                if r.status_code == 200:
                    (OUT_DIR / f"{call_id}.json").write_text(json.dumps(r.json(), ensure_ascii=False), encoding="utf-8")
            results.append({"speaker": spk, "case_id": case_id, "call_id": call_id, "pass": case_ok, "turns": out})
            order = {c: i for i, c in enumerate(dict.fromkeys(r["case_id"] for r in rows()))}
            merged = sorted(keep + results, key=lambda r: (r["speaker"], order.get(r["case_id"], 99)))
            res_file.write_text(json.dumps(merged, ensure_ascii=False, indent=1), encoding="utf-8")
    return results


def write_report() -> None:
    """docs/AUDIO_TEST_RESULTS.md: the live-server run first, the earlier laptop run as a short comparison."""
    from bench.audio_script import report as table_report
    live = json.loads((ROOT / "bench" / "audio_live_results.json").read_text(encoding="utf-8"))
    md = table_report(live)
    md = md.replace("# Real-voice test results", "# Real-voice test results (live server)", 1)
    md = md.replace(
        "Recordings by two speakers of sentences from the organiser's Test Cases.docx, sent through the same "
        "speech-to-text as a live call (Groq Whisper large-v3-turbo, same prompt and noise filter) and the same "
        "Vaani brain, scored with the text benchmark's expectations.",
        "Recordings by two speakers of sentences from the organiser's Test Cases.docx, streamed as phone calls into the "
        "deployed service on Cloud Run by "
        "`bench/audio_live.py`: speech-to-text, understanding, bank lookups and the spoken reply all ran on the server. "
        "Each case is one call (identity verified first by typed input), scored with the text benchmark's expectations. "
        "B12 was run on the current deployment (revision vaani-00013); the other recordings on the build used for the "
        "live calls (vaani-00011). Response times are in `docs/LATENCY_RESULTS.md`.", 1)
    fails = [t for c in live for t in c["turns"] if not t["ok"]]
    n_rec = sum(len(c["turns"]) for c in live)
    md = re.sub(r"Recordings: (\d+)\.", f"Recordings: {n_rec} (**{n_rec - len(fails)}/{n_rec} passed**).", md, count=1)
    notes = []
    if any(t["clip_id"] == "B12" for t in fails):
        notes.append("- **B12** (\"…ending in 4521. Sorry, I meant 4512\") was answered about 4521 on this build: while Vaani "
                     "was asking which account, the first number was used instead of the corrected one. Fixed in the version "
                     "deployed after this run (`tests/test_live_call_19dec.py`).")
    if any(t["clip_id"] == "A11-2" for t in fails):
        notes.append("- **A11-2** (a one-word \"हाँ\" after Vaani offered the outstanding amount) was transcribed by Whisper as "
                     "\"Huh.\", so Vaani asked the caller to repeat. This is deliberate: Vaani takes a yes only when it clearly "
                     "hears one, so a caller who says \"हाँ\" again gets the answer.")
    if notes:
        md += "\n## Notes on failures\n\n" + "\n".join(notes) + "\n"
    lap_file = ROOT / "bench" / "audio_script_results.json"
    if lap_file.exists():
        lap = json.loads(lap_file.read_text(encoding="utf-8"))
        lt = [t for c in lap for t in c["turns"]]
        md += ("\n## Same recordings, run from a laptop\n\n"
               "Before the live-server run, the same 30 recordings were scored locally (`bench/audio_script.py`): speech-to-text "
               "called from a laptop, the same brain in-process, no voice output. "
               f"Handled correctly: {sum(t['ok'] for t in lt)} of {len(lt)}; word error rate "
               f"{sum(t['wer'] for t in lt) / max(1, len(lt)):.1%}. Its timings are not comparable (home connection, no server).\n")
    (ROOT / "docs" / "AUDIO_TEST_RESULTS.md").write_text(md, encoding="utf-8")
    print("wrote docs/AUDIO_TEST_RESULTS.md")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--server")
    ap.add_argument("--report", action="store_true", help="only rewrite docs/AUDIO_TEST_RESULTS.md from the saved results")
    ap.add_argument("--only", choices=["A", "B"])
    ap.add_argument("--cases", nargs="*", help="only these case ids (e.g. E-en D-hi); results are merged into the existing file")
    a = ap.parse_args()
    if a.report:
        write_report()
        return
    if not a.server:
        ap.error("--server is required")
    if hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    res = asyncio.run(run(a.server, a.only, a.cases))
    turns = [t for r in res for t in r["turns"]]
    print(f"{sum(t['ok'] for t in turns)}/{len(turns)} recordings handled correctly; {sum(r['pass'] for r in res)}/{len(res)} cases")


if __name__ == "__main__":
    main()
