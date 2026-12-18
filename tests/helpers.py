"""Test helpers: drive a Conversation through a script of caller lines."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

os.environ.setdefault("LLM_PROVIDER", "none")
_tmp = Path(tempfile.gettempdir()) / "vaani_test_ops.sqlite"
os.environ.setdefault("OPS_DB", str(_tmp))

from app.core import audit  # noqa: E402
from app.core.dialogue import Conversation  # noqa: E402
from app.mockbank import bank  # noqa: E402
from app.providers.llm import BaseLLM  # noqa: E402

DEMO_ANI = "7107420369"      # Anjali Sharma, CIF100001: 2 Digital accounts, FD, loan, debit 3257, credit 0106 (Zenith+)
DEMO_NAME = "Anjali Sharma"


def fresh() -> None:
    audit.init()
    bank.reset_runtime_state()
    import sqlite3
    from app.config import settings
    con = sqlite3.connect(settings.ops_db)
    con.execute("DELETE FROM caller_memory")
    con.commit()
    con.close()


async def run(lines: list[str], ani: str | None = DEMO_ANI, conv: Conversation | None = None):
    conv = conv or Conversation(BaseLLM(), channel="test", ani=ani)
    out = []
    sms_code = getattr(conv, "_test_sms", None)
    for line in lines:
        if line == "#OTP":
            r = await conv.handle_turn(dtmf=sms_code)
        elif line.startswith("#"):
            r = await conv.handle_turn(dtmf=line[1:])
        else:
            r = await conv.handle_turn(line)
        for a in r.actions:
            if a["type"] == "simulated_sms":
                sms_code = conv._test_sms = a["code"]
        out.append(r)
    return conv, out


async def verified(ani: str = DEMO_ANI, name: str = DEMO_NAME, last4: str = "3257") -> Conversation:
    """A conversation already verified to level 2 through the real auth flow."""
    conv, _ = await run(["what is my balance", name, f"#{last4}"], ani=ani)
    conv.stage, conv.offer, conv.clarify = "normal", None, None
    return conv
