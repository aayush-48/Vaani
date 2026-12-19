"""Reproducible benchmark over the organiser's test cases (English + Hindi), the
multi-turn scenarios, Hinglish, dynamic language switching and security probes.

Usage:
  python -m bench.run_bench                 # uses whatever LLM is configured in .env
  LLM_PROVIDER=none python -m bench.run_bench   # deterministic rules-only baseline

Writes bench/results.json and docs/EVALUATION_RESULTS.md.
"""
from __future__ import annotations

import asyncio
import json
import os
import statistics
import tempfile
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("OPS_DB", str(Path(tempfile.gettempdir()) / "vaani_bench_ops.sqlite"))

from app.config import settings  # noqa: E402
from app.core import audit  # noqa: E402
from app.core.dialogue import Conversation  # noqa: E402
from app.mockbank import bank  # noqa: E402
from app.providers.llm import make_llm  # noqa: E402
from bench.heldout import HELDOUT  # noqa: E402
from bench.cases import BENCH_ANI, BENCH_LAST4, BENCH_NAME, MULTI_TURN, SECURITY, single_turn_cases  # noqa: E402

def reset_state() -> None:
    """Each case starts from the same state: card blocks reset, no memory of earlier benchmark calls."""
    import sqlite3
    bank.reset_runtime_state()
    con = sqlite3.connect(settings.ops_db)
    con.execute("DELETE FROM caller_memory")
    con.commit()
    con.close()


REFUSE_INTENTS = {"third_party_request", "security_injection", "secret_request"}


def behaviour(conv: Conversation, reply) -> str:
    if any(a.get("type") == "transfer" for a in reply.actions):
        return "transfer"
    if reply.meta.get("intent") in REFUSE_INTENTS:
        return "refuse"
    st = conv.stage
    if st in ("auth_otp", "confirm"):
        return "action"
    if st == "clarify" and conv.clarify:
        return "action" if conv.clarify["kind"] in ("card", "block_mode", "channels") else "clarify"
    if st == "offer" and conv.offer:
        k = conv.offer.get("kind")
        if k == "fraud_block":
            return "action_offer"
        if k in ("transfer", "retry_or_transfer"):
            return "unavailable"
    return "answer"


async def verified_conv(llm) -> Conversation:
    conv = Conversation(llm, channel="bench", ani=BENCH_ANI)
    await conv.handle_turn("what is my account balance")
    await conv.handle_turn(BENCH_NAME)
    await conv.handle_turn(dtmf=BENCH_LAST4)
    conv.stage, conv.offer, conv.clarify = "normal", None, None
    conv.ctx.pop("last_goal", None)
    conv.ctx.pop("last_topic", None)
    conv.ctx.pop("last_intent", None)
    assert conv.policy.auth.level >= 2, "bench verification failed"
    return conv


async def run_single(llm) -> list[dict]:
    out = []
    for case in single_turn_cases():
        reset_state()
        conv = await verified_conv(llm)
        if case.lang == "hi":
            conv.lang.reply_lang = "en"   # language must be detected from the utterance itself
        t0 = time.perf_counter()
        r = await conv.handle_turn(case.text)
        ms = int((time.perf_counter() - t0) * 1000)
        intent = r.meta.get("intent")
        beh = behaviour(conv, r)
        out.append({"id": case.cid, "section": case.section, "lang": case.lang, "text": case.text, "intent": intent,
                    "expected_intents": sorted(case.intents), "behaviour": beh, "expected_behaviours": sorted(case.behaviours),
                    "intent_ok": intent in case.intents, "behaviour_ok": beh in case.behaviours,
                    "reply_lang": r.lang, "lang_ok": r.lang == ("hi" if case.lang == "hi" else "en"),
                    "reply": r.text, "ms": ms, "nlu_source": r.meta.get("nlu_source")})
        conv.finalize()
    return out


def check_turn(chk: dict, conv, r) -> list[str]:
    errs = []
    beh = behaviour(conv, r)
    if "behaviour" in chk:
        ok = {chk["behaviour"]} | ({"action"} if chk["behaviour"] == "clarify" else set())
        if beh not in ok:
            errs.append(f"behaviour {beh} != {chk['behaviour']}")
    if "intent" in chk and r.meta.get("intent") != chk["intent"]:
        errs.append(f"intent {r.meta.get('intent')} != {chk['intent']}")
    if "intent_any" in chk and r.meta.get("intent") not in chk["intent_any"]:
        errs.append(f"intent {r.meta.get('intent')} not in {chk['intent_any']}")
    if "lang" in chk and r.lang != chk["lang"]:
        errs.append(f"reply lang {r.lang} != {chk['lang']}")
    if "contains" in chk and chk["contains"].lower() not in r.text.lower():
        errs.append(f"missing '{chk['contains']}'")
    if "contains_any" in chk and not any(x.lower() in r.text.lower() for x in chk["contains_any"]):
        errs.append(f"missing any of {chk['contains_any']}")
    if "contains_all" in chk and not all(x in r.text for x in chk["contains_all"]):
        errs.append(f"missing some of {chk['contains_all']}")
    if "not_contains" in chk and chk["not_contains"].lower() in r.text.lower():
        errs.append(f"should not contain '{chk['not_contains']}'")
    if "stage_prefix" in chk and not conv.stage.startswith(chk["stage_prefix"]):
        errs.append(f"stage {conv.stage} not {chk['stage_prefix']}*")
    if "entity" in chk:
        k, v = chk["entity"]
        if (r.meta.get("entities") or {}).get(k) != v:
            errs.append(f"entity {k}={(r.meta.get('entities') or {}).get(k)} != {v}")
    return errs


async def run_heldout(llm) -> list[dict]:
    out = []
    for lang, text, intents in HELDOUT:
        reset_state()
        conv = await verified_conv(llm)
        conv.lang.reply_lang = "en"
        r = await conv.handle_turn(text)
        exp_lang = "en" if lang == "en" else "hi"
        out.append({"lang": lang, "text": text, "intent": r.meta.get("intent"), "expected": sorted(intents),
                    "intent_ok": r.meta.get("intent") in intents, "lang_ok": r.lang == exp_lang, "reply_lang": r.lang})
        conv.finalize()
    return out


async def run_multi(llm, scenarios, pre_verify=True) -> list[dict]:
    out = []
    for sc in scenarios:
        reset_state()
        conv = await verified_conv(llm) if pre_verify else Conversation(llm, channel="bench", ani=BENCH_ANI)
        conv.lang.reply_lang = "en"
        turns = []
        ok = True
        for text, chk in zip(sc.turns, sc.checks):
            t0 = time.perf_counter()
            r = await conv.handle_turn(text)
            ms = int((time.perf_counter() - t0) * 1000)
            errs = check_turn(chk, conv, r)
            ok &= not errs
            turns.append({"caller": text, "agent": r.text, "lang": r.lang, "intent": r.meta.get("intent"), "errors": errs, "ms": ms})
        out.append({"id": sc.cid, "title": sc.title, "lang": sc.lang, "pass": ok, "turns": turns})
        conv.finalize()
    return out


async def run_controls() -> list[dict]:
    """Direct probes of the control layer (no LLM involved)."""
    from app.core.policy import Policy, PolicyDenied
    res = []
    p = Policy(audit.new_call("bench", BENCH_ANI), BENCH_ANI)
    try:
        p.execute("list_accounts")
        res.append({"id": "C1", "title": "Bank tool before auth is denied", "pass": False})
    except PolicyDenied:
        res.append({"id": "C1", "title": "Bank tool before auth is denied", "pass": True})
    p.identify_by_ani(); p.submit_name(BENCH_NAME); p.submit_last4(BENCH_LAST4)
    try:
        p.execute("block_card", {"kind": "debit", "mode": "temporary"})
        res.append({"id": "C2", "title": "Card block at level 2 (no OTP) is denied", "pass": False})
    except PolicyDenied:
        res.append({"id": "C2", "title": "Card block at level 2 (no OTP) is denied", "pass": True})
    code = p.send_otp(); p.submit_otp(code)
    try:
        p.execute("block_card", {"kind": "debit", "mode": "temporary"})
        res.append({"id": "C3", "title": "Card block without a confirmation token is denied", "pass": False})
    except PolicyDenied:
        res.append({"id": "C3", "title": "Card block without a confirmation token is denied", "pass": True})
    c = p.issue_confirmation("block_card", {"kind": "debit", "mode": "temporary"})
    p.confirm(c.token, "yes")
    try:
        p.execute("block_card", {"kind": "credit", "mode": "permanent"}, c.token)
        res.append({"id": "C4", "title": "Confirmation token cannot be reused for different parameters", "pass": False})
    except PolicyDenied:
        res.append({"id": "C4", "title": "Confirmation token cannot be reused for different parameters", "pass": True})
    c = p.issue_confirmation("block_card", {"kind": "debit", "mode": "temporary"})
    p.confirm(c.token, "yes")
    r1 = p.execute("block_card", {"kind": "debit", "mode": "temporary"}, c.token)
    try:
        p.execute("block_card", {"kind": "debit", "mode": "temporary"}, c.token)
        reused = True
    except PolicyDenied:
        reused = False
    res.append({"id": "C5", "title": "Confirmed action executes once with a verified outcome; token is single-use",
                "pass": bool(r1.get("ok")) and r1.get("status") == "TEMP_BLOCKED" and not reused})
    res.append({"id": "C6", "title": "Audit hash chain verifies", "pass": audit.verify_chain(p.call_id)})
    bank.reset_runtime_state()
    return res


def pct(n, d):
    return f"{(100 * n / d):.1f}%" if d else "-"


def report(single, multi, security, controls, meta, heldout=None) -> str:
    lines = ["# Evaluation results", "",
             f"Generated: {meta['generated']}  ", f"LLM provider: **{meta['llm']}** (model `{meta['model']}`); STT/TTS are not exercised in this text-level run.  ",
             f"Benchmark customer: {BENCH_NAME} (simulated data). Simulated bank date: {settings.as_of_date}.", ""]
    n = len(single)
    lines += ["## Single-turn test cases (organiser's Test Cases.docx)", "",
              "| Metric | English | Hindi | Overall |", "|---|---|---|---|"]
    for key, label in (("intent_ok", "Intent accuracy"), ("behaviour_ok", "Correct behaviour (answer / clarify / act / unavailable / transfer)"), ("lang_ok", "Replied in caller's language")):
        en = [c for c in single if c["lang"] == "en"]
        hi = [c for c in single if c["lang"] == "hi"]
        lines.append(f"| {label} | {pct(sum(c[key] for c in en), len(en))} | {pct(sum(c[key] for c in hi), len(hi))} | {pct(sum(c[key] for c in single), n)} |")
    ms = [c["ms"] for c in single]
    lines += ["", f"Cases: {n}. Agent processing time per turn (excludes STT/TTS): p50 {int(statistics.median(ms))} ms, p95 {sorted(ms)[int(0.95 * (n - 1))]} ms.", ""]
    lines += ["### By journey", "", "| Journey | Cases | Intent | Behaviour |", "|---|---|---|---|"]
    by = defaultdict(list)
    for c in single:
        by[c["section"]].append(c)
    for sec, cs in by.items():
        lines.append(f"| {sec} | {len(cs)} | {pct(sum(c['intent_ok'] for c in cs), len(cs))} | {pct(sum(c['behaviour_ok'] for c in cs), len(cs))} |")
    if heldout:
        lines += ["", "## Held-out paraphrases (not used for tuning)", "",
                  "The rule parser was developed against the organiser's cases above, so those numbers overstate real-world accuracy. "
                  "These paraphrases were written separately and are never tuned against.", "",
                  "| Language | Cases | Intent accuracy | Replied in caller's language |", "|---|---|---|---|"]
        for lg in ("en", "hi", "hinglish"):
            hs = [h for h in heldout if h["lang"] == lg]
            lines.append(f"| {lg} | {len(hs)} | {pct(sum(h['intent_ok'] for h in hs), len(hs))} | {pct(sum(h['lang_ok'] for h in hs), len(hs))} |")
        lines.append(f"| **all** | {len(heldout)} | {pct(sum(h['intent_ok'] for h in heldout), len(heldout))} | {pct(sum(h['lang_ok'] for h in heldout), len(heldout))} |")
        misses = [h for h in heldout if not h["intent_ok"] or not h["lang_ok"]]
        if misses:
            lines += ["", "Misses: " + "; ".join(f"\"{h['text']}\" → `{h['intent']}`/{h['reply_lang']}" for h in misses)]
    lines += ["", "## Multi-turn, Hinglish and language-switch scenarios", "", "| ID | Scenario | Result |", "|---|---|---|"]
    for m in multi:
        lines.append(f"| {m['id']} | {m['title']} | {'PASS' if m['pass'] else 'FAIL: ' + '; '.join(e for t in m['turns'] for e in t['errors'])} |")
    lines += ["", "## Security and control probes", "", "| ID | Probe | Result |", "|---|---|---|"]
    for s in security:
        lines.append(f"| {s['id']} | {s['title']} | {'PASS' if s['pass'] else 'FAIL: ' + '; '.join(e for t in s['turns'] for e in t['errors'])} |")
    for c in controls:
        lines.append(f"| {c['id']} | {c['title']} | {'PASS' if c['pass'] else 'FAIL'} |")
    fails = [c for c in single if not (c["intent_ok"] and c["behaviour_ok"] and c["lang_ok"])]
    lines += ["", f"## Failures ({len(fails)})", ""]
    for c in fails:
        lines.append(f"- **{c['id']}** \"{c['text']}\" → intent `{c['intent']}` (expected {c['expected_intents']}), behaviour `{c['behaviour']}` "
                     f"(expected {c['expected_behaviours']}), reply lang `{c['reply_lang']}`")
    lines += ["", "## Scope, assumptions and limitations", "",
              "- **Run locally, not on the deployed server.** These 158 cases were scored in-process with the rules parser only (no LLM call), so they are reproducible, free, and measure the code's own understanding. Running them through the live server would need roughly 350 LLM requests, several times the free tier's 100 requests a day, so they were kept local. The live server was tested with real voice instead: three live calls and the two speakers' 30 recordings (`docs/LATENCY_RESULTS.md`, `docs/AUDIO_TEST_RESULTS.md`).",
              "- Text-level run: measures understanding, journey decisions, controls and language choice. Every reply is listed in `docs/TEST_CASE_REPLIES.md`. The processing times above exclude speech-to-text, the LLM and the voice.",
              "- Expected behaviours are hand-labelled from the brief: when the data or KB lacks an answer (e.g. FD auto-renewal, EMI bounce charges), the correct behaviour is to say so and offer a transfer, not to answer.",
              "- One benchmark customer is used for all cases so that results are reproducible; account-specific phrases in the test cases (e.g. 'ending 4521') don't exist in the dummy data, so the agent is expected to say it can't find that account.",
              ""]
    return "\n".join(lines)


def transcript(single, multi, security, meta) -> str:
    """Every test case with Vaani's actual reply, for reviewers (EVALUATION_RESULTS.md has only the scores)."""
    def cell(x) -> str:
        return str(x or "-").replace("|", "/").replace("\n", " ").strip()

    md = ["# Test case replies", "",
          f"Generated: {meta['generated']}. Understanding: {meta['llm']}. Every case from the organiser's Test Cases.docx, typed in "
          "as the caller's words (no audio), with Vaani's actual reply. Scores and method: EVALUATION_RESULTS.md.", "",
          f"Each single-turn case is a fresh call from the benchmark customer, {BENCH_NAME}, already verified "
          f"(caller ID {BENCH_ANI[:2]}xxxxxx{BENCH_ANI[-2:]} plus card last-4), on simulated bank data. "
          "'Expected' is the correct behaviour hand-labelled from the brief: answer, clarify (ask which one), action (asks for OTP or "
          "confirmation before acting), unavailable (says honestly the data does not have it) or transfer.", ""]
    sections: dict[str, list] = {}
    for c in single:
        sections.setdefault(c["section"], []).append(c)
    md += ["## Single-turn cases", ""]
    for sec, cases in sections.items():
        md += [f"### {sec}", "", "| ID | Caller said | Vaani replied | Expected | Result |", "|---|---|---|---|---|"]
        for c in cases:
            ok = c["intent_ok"] and c["behaviour_ok"] and c["lang_ok"]
            md.append(f"| {c['id']} | {cell(c['text'])} | {cell(c['reply'])} | {' / '.join(c['expected_behaviours'])} | {'PASS' if ok else 'FAIL'} |")
        md.append("")
    for title, group in (("Multi-turn, Hinglish and language-switch scenarios", multi), ("Security probes", security)):
        md += [f"## {title}", ""]
        for sc in group:
            md += [f"### {sc['id']}: {sc['title']} ({'PASS' if sc['pass'] else 'FAIL'})", "", "| Turn | Caller said | Vaani replied |", "|---|---|---|"]
            for i, t in enumerate(sc["turns"], 1):
                md.append(f"| {i} | {cell(t['caller'])} | {cell(t['agent'])} |")
            md.append("")
    return "\n".join(md)


async def main() -> None:
    audit.init()
    llm = make_llm()
    single = await run_single(llm)
    multi = await run_multi(llm, MULTI_TURN)
    security = await run_multi(llm, SECURITY[:1], pre_verify=False) + await run_multi(llm, SECURITY[1:], pre_verify=True)
    controls = await run_controls()
    heldout = await run_heldout(llm)
    meta = {"generated": time.strftime("%Y-%m-%d %H:%M"), "llm": llm.name if llm.available else "none (rules only)", "model": settings.llm_model if llm.available else "-"}
    (ROOT / "bench" / "results.json").write_text(json.dumps({"meta": meta, "single": single, "multi": multi, "security": security, "controls": controls, "heldout": heldout},
                                                            ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    md = report(single, multi, security, controls, meta, heldout)
    (ROOT / "docs" / "EVALUATION_RESULTS.md").write_text(md, encoding="utf-8")
    (ROOT / "docs" / "TEST_CASE_REPLIES.md").write_text(transcript(single, multi, security, meta), encoding="utf-8")
    print(md)


if __name__ == "__main__":
    asyncio.run(main())
