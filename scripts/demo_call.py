"""Scripted end-to-end call covering the four journeys the brief requires (informational,
personalised, controlled action, human transfer) plus a mid-call language switch.
Prints the conversation and writes the full audit trail to docs/sample_audit_trail.json.

Usage: python -m scripts.demo_call
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

from app.core import audit
from app.core.dialogue import Conversation
from app.mockbank import bank
from app.providers.llm import make_llm

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = [
    ("say", "What is the FD rate for senior citizens for 3 years?"),                 # informational (KB / rates sheet)
    ("say", "And what's my credit card outstanding?"),                               # personalised -> authentication
    ("say", "Anjali Sharma"),
    ("key", "3257"),
    ("say", "मेरे डेबिट कार्ड पर ऑनलाइन ट्रांजैक्शन चालू कर दीजिए"),                    # language switch + controlled action
    ("key", "OTP"),
    ("say", "हाँ"),
    ("say", "Mujhe naya card chahiye, kisi executive se baat karwa dijiye"),         # human transfer with context
]


async def main() -> None:
    audit.init()
    bank.reset_runtime_state()
    conv = Conversation(make_llm(), channel="demo_script", ani="7107420369")
    print("VAANI:", conv.greeting().text)
    otp = None
    for kind, text in SCRIPT:
        if kind == "key":
            digits = otp if text == "OTP" else text
            print(f"CALLER [keypad]: {'•' * len(digits)}")
            r = await conv.handle_turn(dtmf=digits)
        else:
            print("CALLER:", text)
            r = await conv.handle_turn(text)
        for a in r.actions:
            if a["type"] == "simulated_sms":
                otp = a["code"]
                print("   [simulated SMS sent to registered mobile]")
            if a["type"] == "transfer":
                print(f"   [transferred to {a['department']} team, handoff {a['handoff_id']}]")
        print(f"VAANI ({r.lang}):", r.text)
    conv.finalize()
    trail = audit.get_call(conv.call_id)
    out = ROOT / "docs" / "sample_audit_trail.json"
    out.write_text(json.dumps(trail, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(f"\n{len(trail['events'])} audit records, hash chain valid: {trail['chain_valid']} -> {out}")
    bank.reset_runtime_state()


if __name__ == "__main__":
    asyncio.run(main())
