"""Speech-recognition benchmark: word/character error rate, language detection and latency
for the configured STT provider.

Usage:
  python -m bench.audio_bench                       # the 3 organiser recordings vs. reference transcripts
  python -m bench.audio_bench --manifest my.csv     # your own clips: path,lang,reference_text

Recordings are whole calls with both speakers mixed, so WER is computed against the full
reference transcript of the call. Hindi and English are compared after transliterating both
sides to a common Latin consonant skeleton, so "अकाउंट" vs "account" isn't counted as an error twice over.
Requires ffmpeg on PATH. Writes bench/audio_results.json.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from app.core.nlu_rules import name_key, translit
from app.providers.stt import make_stt

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / "bench" / "recordings_reference.json"


def _ffmpeg() -> str:
    """ffmpeg from PATH, or from a winget install a terminal opened before the install can't see yet."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    pkgs = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    for exe in sorted(pkgs.glob("*FFmpeg*/*/bin/ffmpeg.exe")):
        return str(exe)
    raise SystemExit("ffmpeg not found: install it (winget install Gyan.FFmpeg) and open a new terminal.")


def load_pcm(path: Path) -> bytes:
    return subprocess.run([_ffmpeg(), "-v", "error", "-i", str(path), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                          check=True, capture_output=True).stdout


def normalise(s: str) -> list[str]:
    s = translit(s)
    s = re.sub(r"\(\d+:\d+\)|speaker \d", " ", s.lower())
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    # consonant skeleton per word: spelling variants across scripts ("bata"/"bta", "dijiye"/"dijie") compare equal
    return [name_key(w) or w for w in s.split()]


def edit_distance(a: list, b: list) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


async def run(items: list[dict]) -> list[dict]:
    stt = make_stt()
    if not stt.available:
        raise SystemExit("No STT provider configured (set STT_PROVIDER and keys in .env).")
    out = []
    for it in items:
        pcm = load_pcm(Path(it["path"]))
        t0 = time.perf_counter()
        res = await stt.transcribe(pcm)
        ms = int((time.perf_counter() - t0) * 1000)
        ref, hyp = normalise(it["reference"]), normalise(res.text)
        wer = edit_distance(ref, hyp) / max(1, len(ref))
        cer = edit_distance(list("".join(ref)), list("".join(hyp))) / max(1, len("".join(ref)))
        out.append({"file": Path(it["path"]).name, "lang": it.get("lang"), "detected_lang": res.language, "audio_s": round(len(pcm) / 32000, 1),
                    "stt_ms": ms, "real_time_factor": round(ms / 1000 / max(0.1, len(pcm) / 32000), 3), "wer": round(wer, 3), "cer": round(cer, 3),
                    "hypothesis": res.text})
        print(f"{out[-1]['file']:28s} WER {wer:.2%}  CER {cer:.2%}  lang {res.language}  {ms} ms for {out[-1]['audio_s']} s audio")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest")
    args = ap.parse_args()
    if args.manifest:
        with open(args.manifest, encoding="utf-8") as f:
            items = [{"path": r["path"], "lang": r.get("lang"), "reference": r["reference_text"]} for r in csv.DictReader(f)]
    else:
        refs = json.loads(REF.read_text(encoding="utf-8"))
        items = [{"path": str(ROOT / "data" / "raw" / "recordings" / r["file"]), "lang": r["lang"], "reference": r["reference"]} for r in refs]
    results = asyncio.run(run(items))
    (ROOT / "bench" / "audio_results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
