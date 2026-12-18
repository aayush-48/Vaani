"""Text-mode conversation with the agent (same brain as the voice call).

Usage:
  python -m scripts.chat_cli --ani 7107420369
Type caller lines. Keypad input: prefix with '#', e.g.  #3257   (OTP: #123456).
'/quit' ends the call.
"""
from __future__ import annotations

import argparse
import asyncio

from app.core import audit
from app.core.dialogue import Conversation
from app.providers.llm import make_llm


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ani", default=None, help="simulated caller number")
    args = ap.parse_args()
    audit.init()
    conv = Conversation(make_llm(), channel="text", ani=args.ani)
    print(f"[{conv.call_id}]  LLM: {conv.llm.name} {'(available)' if conv.llm.available else '(rules only)'}")
    print("AGENT:", conv.greeting().text)
    while not conv.ended:
        try:
            line = input("YOU:   ").strip()
        except EOFError:
            break
        if line == "/quit":
            break
        reply = await (conv.handle_turn(dtmf=line[1:]) if line.startswith("#") else conv.handle_turn(line))
        for a in reply.actions:
            if a["type"] == "simulated_sms":
                print(f"   [SIMULATED SMS to registered mobile] {a['text']}")
            elif a["type"] == "transfer":
                print(f"   [TRANSFER -> {a['department']}  handoff {a['handoff_id']}]")
        print(f"AGENT ({reply.lang}, {reply.meta.get('processing_ms')} ms):", reply.text)
    conv.finalize()
    print("audit chain valid:", audit.verify_chain(conv.call_id))


if __name__ == "__main__":
    asyncio.run(main())
