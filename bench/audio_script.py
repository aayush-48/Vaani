"""Real-voice test: two people record sentences from the organiser's 'Test Cases.docx'; each recording goes
through the same speech-to-text as a live call and the transcript through the same Vaani brain, scored with
the text benchmark's expectations.

  python -m bench.audio_script --write-manifest   # (re)write bench/recordings/manifest.csv from CLIPS below
  python -m bench.audio_script                    # score every recording found in bench/recordings/
  python -m bench.audio_script --only A           # just speaker A's clips

Recordings: bench/recordings/<clip_id>.<m4a|wav|mp3|ogg|webm|aac> (e.g. A07.m4a, A10-2.m4a for turn 2).
If a speaker says a sentence differently, they write what they actually said in the manifest's
'spoken_text' column; error rates are measured against that.
Writes bench/audio_script_results.json and docs/AUDIO_TEST_RESULTS.md. Requires ffmpeg.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import tempfile
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("OPS_DB", str(Path(tempfile.gettempdir()) / "vaani_bench_ops.sqlite"))   # never the live call log
REC_DIR = ROOT / "bench" / "recordings"
MANIFEST = REC_DIR / "manifest.csv"
AUDIO_EXT = (".m4a", ".wav", ".mp3", ".ogg", ".webm", ".aac", ".opus", ".flac")

# (clip_id, case_id). Turns of a multi-turn case get one clip each: A10-1, A10-2, ...
# All clips are recorded in one ordinary room. Each speaker takes one question from every one of the 8 sections,
# alternating languages; the other speaker takes the same section in the other language, so every section is heard
# in English and Hindi, in two voices. Plus one Hinglish sentence each and conversations A, B, C, D, E, G and LS-2.
CLIPS: dict[str, list[tuple[str, str]]] = {
    "A": [
        ("A01", "1.1-en"), ("A02", "2.1-hi"), ("A03", "3.1-en"), ("A04", "4.8-hi"), ("A05", "5.4-en"),
        ("A06", "6.1-hi"), ("A07", "7.1-en"), ("A08", "8.3-hi"), ("A09", "H1"),
        ("A10", "E-en"), ("A11", "D-hi"), ("A12", "G-hi"),
    ],
    "B": [
        ("B01", "1.2-hi"), ("B02", "2.4-en"), ("B03", "3.4-hi"), ("B04", "4.6-en"), ("B05", "5.2-hi"),
        ("B06", "6.4-en"), ("B07", "7.6-hi"), ("B08", "8.7-en"), ("B09", "H4"),
        ("B10", "A-hi"), ("B11", "C-hi"), ("B12", "B-en"), ("B13", "LS-2"),
    ],
}
LANG_LABEL = {"en": "English", "hi": "Hindi", "hinglish": "Hinglish", "mixed": "Mixed"}


def rows() -> list[dict]:
    """One row per recording to make, in speaking order."""
    from bench.cases import MULTI_TURN, single_turn_cases
    single = {c.cid: c for c in single_turn_cases()}
    multi = {m.cid: m for m in MULTI_TURN}
    out = []
    for spk, clips in CLIPS.items():
        for clip_id, case_id in clips:
            if case_id in single:
                c = single[case_id]
                out.append({"clip_id": clip_id, "speaker": spk, "case_id": case_id, "turn": "", "lang": c.lang,
                            "section": c.section, "text": c.text})
                continue
            m = multi[case_id]
            for i, text in enumerate(m.turns, 1):
                lang = m.lang
                if lang == "mixed":   # per-turn language for the language-switch scenario
                    lang = "hi" if any("\u0900" <= ch <= "\u097f" for ch in text) else "en"
                out.append({"clip_id": f"{clip_id}-{i}" if len(m.turns) > 1 else clip_id, "speaker": spk, "case_id": case_id,
                            "turn": str(i) if len(m.turns) > 1 else "", "lang": lang, "section": m.title, "text": text})
    return out


def write_manifest() -> None:
    REC_DIR.mkdir(parents=True, exist_ok=True)
    with open(MANIFEST, "w", encoding="utf-8-sig", newline="") as f:   # BOM so Excel shows Hindi correctly
        w = csv.writer(f)
        w.writerow(["clip_id", "speaker", "case_id", "turn", "language", "sentence", "spoken_text"])
        for r in rows():
            w.writerow([r["clip_id"], r["speaker"], r["case_id"], r["turn"], LANG_LABEL[r["lang"]], r["text"], ""])
    print(f"wrote {MANIFEST} ({len(rows())} recordings)")


def _read_manifest() -> dict[str, str]:
    """clip_id -> what was actually said, if the speaker filled 'spoken_text'."""
    if not MANIFEST.exists():
        return {}
    with open(MANIFEST, encoding="utf-8-sig") as f:
        return {r["clip_id"]: (r.get("spoken_text") or "").strip() for r in csv.DictReader(f)}


def _find_audio(clip_id: str, folder: Path) -> Path | None:
    for p in sorted(folder.glob(f"{clip_id}.*")):
        if p.suffix.lower() in AUDIO_EXT:
            return p
    return None


async def score(only: str | None = None, folder: Path = REC_DIR) -> list[dict]:
    from bench.audio_bench import edit_distance, load_pcm, normalise
    from bench.cases import MULTI_TURN, single_turn_cases
    from bench.run_bench import behaviour, check_turn, reset_state, verified_conv
    from app.providers.llm import BaseLLM, make_llm
    from app.providers.stt import looks_like_noise, make_stt

    from app.core import audit
    audit.init()
    stt, llm = make_stt(), make_llm()
    if not stt.available:
        raise SystemExit("No speech-to-text configured (STT_PROVIDER / keys in .env).")
    single = {c.cid: c for c in single_turn_cases()}
    multi = {m.cid: m for m in MULTI_TURN}
    spoken = _read_manifest()
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows():
        if not only or r["speaker"] == only:
            groups[(r["speaker"], r["case_id"])].append(r)

    results = []
    for (spk, case_id), turns in groups.items():
        audio = [(t, _find_audio(t["clip_id"], folder)) for t in turns]
        if any(p is None for _, p in audio):
            missing = [t["clip_id"] for t, p in audio if p is None]
            print(f"skip {case_id} ({spk}): no recording for {', '.join(missing)}")
            continue
        reset_state()
        conv = await verified_conv(BaseLLM())   # identity verified with the rules parser: saves 3 Groq requests a case
        conv.llm = llm
        conv.lang.reply_lang = "en"         # language must come from the speech itself
        case_ok, turn_out = True, []
        for i, (t, path) in enumerate(audio):
            pcm = load_pcm(path)
            secs = len(pcm) / 32000
            t0 = time.perf_counter()
            res = await stt.transcribe(pcm)
            stt_ms = int((time.perf_counter() - t0) * 1000)
            ref_text = spoken.get(t["clip_id"]) or t["text"]
            ref, hyp = normalise(ref_text), normalise(res.text)
            wer = edit_distance(ref, hyp) / max(1, len(ref))
            noise = looks_like_noise(res, secs)
            row = {"clip_id": t["clip_id"], "speaker": spk, "case_id": case_id, "lang": t["lang"],
                   "audio_s": round(secs, 1), "stt_ms": stt_ms, "said": ref_text, "heard": res.text, "wer": round(wer, 3),
                   "detected_lang": res.language, "discarded_as_noise": noise}
            if noise:
                row.update(ok=False, errors=[f"transcript discarded as noise ({noise})"])
            else:
                await asyncio.sleep(6.5 if llm.available else 0)    # stay under Groq's 10 requests/minute
                r = await conv.handle_turn(res.text, stt_lang=res.language)
                beh, intent = behaviour(conv, r), r.meta.get("intent")
                if case_id in single:
                    c = single[case_id]
                    errs = [] if intent in c.intents else [f"intent {intent} not in {sorted(c.intents)}"]
                    errs += [] if beh in c.behaviours else [f"behaviour {beh} not in {sorted(c.behaviours)}"]
                    want_lang = "hi" if c.lang == "hi" else "en"
                    errs += [] if r.lang == want_lang else [f"replied in {r.lang}, caller spoke {c.lang}"]
                else:
                    errs = check_turn(multi[case_id].checks[i], conv, r)
                row.update(ok=not errs, errors=errs, intent=intent, behaviour=beh, reply=r.text, reply_lang=r.lang)
            case_ok &= row["ok"]
            turn_out.append(row)
            print(f"{t['clip_id']:7s} WER {wer:6.1%}  {'PASS' if row['ok'] else 'FAIL ' + '; '.join(row['errors'])}")
            if noise:
                break
        conv.finalize()
        results.append({"speaker": spk, "case_id": case_id, "pass": case_ok, "turns": turn_out})
    return results


def report(results: list[dict]) -> str:
    turns = [t for r in results for t in r["turns"]]
    if not turns:
        return "# Real-voice test results\n\nNo recordings found in bench/recordings/.\n"

    def line(label, ts):
        if not ts:
            return None
        wer = sum(t["wer"] for t in ts) / len(ts)
        ok = sum(1 for t in ts if t["ok"]) / len(ts)
        return f"| {label} | {len(ts)} | {wer:.1%} | {ok:.0%} |"

    md = ["# Real-voice test results", "",
          "Recordings by two speakers of sentences from the organiser's Test Cases.docx, sent through the same "
          "speech-to-text as a live call (Groq Whisper large-v3-turbo, same prompt and noise filter) and the same "
          "Vaani brain, scored with the text benchmark's expectations.", "",
          f"Cases: {len(results)} ({sum(r['pass'] for r in results)} passed). Recordings: {len(turns)}.", "",
          "| Group | Recordings | Word error rate | Handled correctly |", "|---|---|---|---|"]
    md.append(line("**All**", turns))
    for lang in ("en", "hi", "hinglish"):
        md.append(line(LANG_LABEL[lang], [t for t in turns if t["lang"] == lang]))
    for spk in sorted({t["speaker"] for t in turns}):
        md.append(line(f"Speaker {spk}", [t for t in turns if t["speaker"] == spk]))
    md = [m for m in md if m is not None]
    md += ["", "Word error rate compares what was said with what speech-to-text heard (Hindi and English compared on a common "
           "transliteration). 'Handled correctly' means Vaani still understood the request and did the right thing, "
           "which matters more: a misheard filler word often changes nothing.", "",
           "## Every recording", "",
           "Turns of one conversation (A10-1, A10-2, ...) were played into the same call, one after another.", "",
           "| Clip | Case | Language | Caller said | Speech-to-text heard | WER | Vaani replied | Result |",
           "|---|---|---|---|---|---|---|---|"]

    def cell(s: str) -> str:
        return (s or "").replace("|", "/").replace("\n", " ").strip() or "-"

    for t in turns:
        res = "PASS" if t["ok"] else "FAIL: " + "; ".join(t["errors"])
        reply = t.get("reply") or ("(not passed to Vaani: " + "; ".join(t["errors"]) + ")" if t.get("discarded_as_noise") else "")
        md.append(f"| {t['clip_id']} | {t['case_id']} | {LANG_LABEL[t['lang']]} | {cell(t['said'])} | {cell(t['heard'])} | "
                  f"{t['wer']:.0%} | {cell(reply)} | {cell(res)} |")
    return "\n".join(md) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write-manifest", action="store_true")
    ap.add_argument("--only", choices=sorted(CLIPS))
    ap.add_argument("--dir", type=Path, default=REC_DIR, help="folder holding the recordings (default bench/recordings)")
    a = ap.parse_args()
    if a.write_manifest:
        write_manifest()
        return
    if hasattr(asyncio, "WindowsSelectorEventLoopPolicy"):     # avoids a spurious "Event loop is closed" at exit on Windows
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    results = asyncio.run(score(a.only, a.dir))
    (ROOT / "bench" / "audio_script_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    (ROOT / "docs" / "AUDIO_TEST_RESULTS.md").write_text(report(results), encoding="utf-8")
    print("wrote docs/AUDIO_TEST_RESULTS.md")


if __name__ == "__main__":
    main()
