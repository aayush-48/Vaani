"""Control layer: authentication, authorisation, confirmation and bank policy.

The conversational AI cannot bypass this module:
- it never receives the CIF, full account/card numbers or credentials;
- every bank call goes through `Policy.execute`, which checks the caller's
  verified auth level for that tool;
- state-changing tools also need a single-use confirmation token, bound to the
  exact parameters, issued only after the caller has heard a read-back and said
  yes (parsed deterministically, not by the LLM);
- every decision (allow / deny + reason) and system call is written to the audit log.

Auth levels
  0 anonymous      -> public knowledge-base answers only
  1 identified     -> mobile number + name matched (no disclosure yet)
  2 verified       -> + last-4 of a card/account they hold (keypad)  -> personal information
  3 step-up        -> + one-time password typed on the keypad        -> card block / unblock / controls
If the call does not come from the registered mobile number, level 2 also needs the OTP.
"""
from __future__ import annotations

import hashlib
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from app.config import settings
from app.core import audit
from app.mockbank import bank


class PolicyDenied(Exception):
    def __init__(self, reason: str, need_level: int | None = None):
        super().__init__(reason)
        self.reason = reason
        self.need_level = need_level


TOOLS: dict[str, tuple[int, bool, Callable[..., dict]]] = {
    # name: (min auth level, needs confirmation, function)
    "list_accounts": (2, False, bank.list_accounts),
    "get_transactions": (2, False, bank.get_transactions),
    "get_fd": (2, False, bank.get_fd),
    "get_loan": (2, False, bank.get_loan),
    "get_credit_card": (2, False, bank.get_credit_card),
    "get_debit_card": (2, False, bank.get_debit_card),
    "relationship_summary": (2, False, bank.relationship_summary),
    "block_card": (3, True, bank.block_card),
    "unblock_card": (3, True, bank.unblock_card),
    "set_debit_controls": (3, True, bank.set_debit_controls),
}


@dataclass
class Confirmation:
    token: str
    tool: str
    params: dict[str, Any]
    params_hash: str
    issued_at: float
    confirmed: bool = False
    used: bool = False


@dataclass
class AuthState:
    level: int = 0
    cif: str | None = None
    ani: str | None = None
    ani_match: bool = False
    candidate_cif: str | None = None
    mobile_given: bool = False
    name_ok: bool = False
    attempts: dict[str, int] = field(default_factory=lambda: {"mobile": 0, "name": 0, "last4": 0, "otp": 0})
    locked: bool = False
    _otp_hash: str | None = None
    _otp_expiry: float = 0.0


def _h(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


class Policy:
    def __init__(self, call_id: str, ani: str | None):
        self.call_id = call_id
        self.auth = AuthState(ani=ani)
        self._pending: dict[str, Confirmation] = {}

    # ---------------- authentication -------------------------------------------
    def identify_by_ani(self) -> str | None:
        if not self.auth.ani:
            return None
        cif = bank.find_cif_by_mobile(self.auth.ani)
        if cif:
            self.auth.candidate_cif, self.auth.ani_match, self.auth.mobile_given = cif, True, True
        audit.log(self.call_id, "auth_step", {"step": "ani_lookup", "matched": bool(cif)})
        return cif

    def submit_mobile(self, digits: str) -> str:
        """returns ok | invalid | no_match | locked"""
        if len(digits) != 10:
            self._fail("mobile")
            audit.log(self.call_id, "auth_step", {"step": "mobile", "result": "invalid_format"})
            return "locked" if self.auth.locked else "invalid"
        cif = bank.find_cif_by_mobile(digits)
        if not cif:
            self._fail("mobile")
            audit.log(self.call_id, "auth_step", {"step": "mobile", "result": "no_match"})
            return "locked" if self.auth.locked else "no_match"
        self.auth.candidate_cif, self.auth.mobile_given = cif, True
        self.auth.ani_match = bool(self.auth.ani and bank.find_cif_by_mobile(self.auth.ani) == cif)
        audit.log(self.call_id, "auth_step", {"step": "mobile", "result": "ok", "ani_match": self.auth.ani_match})
        return "ok"

    def submit_name(self, spoken: str) -> str:
        from app.core.nlu_rules import name_matches
        rec = bank.identity_record(self.auth.candidate_cif or "")
        if rec and name_matches(spoken, rec["name"]):
            self.auth.name_ok = True
            self.auth.level = max(self.auth.level, 1)
            audit.log(self.call_id, "auth_step", {"step": "name", "result": "ok", "level": 1})
            return "ok"
        self._fail("name")
        audit.log(self.call_id, "auth_step", {"step": "name", "result": "no_match"})
        return "locked" if self.auth.locked else "no_match"

    def submit_last4(self, digits: str) -> str:
        rec = bank.identity_record(self.auth.candidate_cif or "")
        if rec and self.auth.name_ok and len(digits) == 4 and digits in rec["last4_factors"]:
            if self.auth.ani_match:
                self._grant(2)
            audit.log(self.call_id, "auth_step", {"step": "last4", "result": "ok", "matched": rec.get("last4_kinds", {}).get(digits),
                                                   "level": self.auth.level, "otp_required": not self.auth.ani_match})
            return "ok"
        self._fail("last4")
        audit.log(self.call_id, "auth_step", {"step": "last4", "result": "no_match"})
        return "locked" if self.auth.locked else "no_match"

    def last4_ok_pending_otp(self) -> bool:
        return self.auth.name_ok and self.auth.level < 2 and not self.auth.ani_match

    def send_otp(self) -> str:
        """Simulated SMS. Returns the code for the demo phone panel only; never logged or sent to the LLM."""
        code = f"{secrets.randbelow(10**6):06d}"
        self.auth._otp_hash = _h(self.call_id + code)
        self.auth._otp_expiry = time.time() + settings.otp_ttl_s
        audit.log(self.call_id, "auth_step", {"step": "otp_sent", "channel": "simulated_sms"})
        return code

    def submit_otp(self, digits: str) -> str:
        if not self.auth._otp_hash or time.time() > self.auth._otp_expiry:
            audit.log(self.call_id, "auth_step", {"step": "otp", "result": "expired"})
            return "expired"
        if _h(self.call_id + digits) == self.auth._otp_hash:
            self.auth._otp_hash = None
            self._grant(3)
            audit.log(self.call_id, "auth_step", {"step": "otp", "result": "ok", "level": 3})
            return "ok"
        self._fail("otp")
        audit.log(self.call_id, "auth_step", {"step": "otp", "result": "no_match"})
        return "locked" if self.auth.locked else "no_match"

    def _grant(self, level: int) -> None:
        self.auth.level = max(self.auth.level, level)
        self.auth.cif = self.auth.candidate_cif
        audit.update_call(self.call_id, cif=self.auth.cif, auth_level=self.auth.level)

    def _fail(self, factor: str) -> None:
        self.auth.attempts[factor] += 1
        if self.auth.attempts[factor] >= settings.max_auth_attempts:
            self.auth.locked = True
            audit.log(self.call_id, "security", {"event": "auth_locked", "factor": factor})

    # ---------------- authorisation + execution ----------------------------------------
    def required_level(self, tool: str) -> int:
        return TOOLS[tool][0]

    def can(self, tool: str) -> bool:
        return self.auth.level >= TOOLS[tool][0] and self.auth.cif is not None

    def issue_confirmation(self, tool: str, params: dict[str, Any]) -> Confirmation:
        c = Confirmation(secrets.token_hex(8), tool, dict(params), _h(repr(sorted(params.items()))), time.time())
        self._pending = {c.token: c}  # only one outstanding confirmation at a time
        audit.log(self.call_id, "confirmation_requested", {"tool": tool, "params": params, "token": c.token[:6]})
        return c

    def confirm(self, token: str, answer: str) -> bool:
        c = self._pending.get(token)
        if not c or c.used or time.time() - c.issued_at > 120:
            audit.log(self.call_id, "confirmation", {"token": token[:6], "result": "expired_or_unknown"})
            return False
        c.confirmed = answer == "yes"
        audit.log(self.call_id, "confirmation", {"tool": c.tool, "token": token[:6], "answer": answer})
        if not c.confirmed:
            self._pending.pop(token, None)
        return c.confirmed

    def execute(self, tool: str, params: dict[str, Any] | None = None, token: str | None = None) -> dict[str, Any]:
        params = params or {}
        if tool not in TOOLS:
            self._decision(tool, False, "unknown_tool")
            raise PolicyDenied("unknown_tool")
        min_level, needs_conf, fn = TOOLS[tool]
        if self.auth.locked and self.auth.level < min_level:
            self._decision(tool, False, "auth_locked")
            raise PolicyDenied("auth_locked", min_level)
        if self.auth.level < min_level or not self.auth.cif:
            self._decision(tool, False, "insufficient_auth", have=self.auth.level, need=min_level)
            raise PolicyDenied("insufficient_auth", min_level)
        if needs_conf:
            c = self._pending.get(token or "")
            if not c or not c.confirmed or c.used or c.tool != tool or c.params_hash != _h(repr(sorted(params.items()))):
                self._decision(tool, False, "no_valid_confirmation")
                raise PolicyDenied("no_valid_confirmation")
            c.used = True
            self._pending.pop(c.token, None)
        self._decision(tool, True, "ok", level=self.auth.level)
        t0 = time.perf_counter()
        try:
            result = fn(self.auth.cif, **params)
        except bank.BankUnavailable as e:
            ms = int((time.perf_counter() - t0) * 1000)
            audit.log(self.call_id, "system_call", {"tool": tool, "params": params, "ok": False, "error": str(e), "latency_ms": ms, "simulated": True})
            raise
        ms = int((time.perf_counter() - t0) * 1000)
        audit.log(self.call_id, "system_call", {"tool": tool, "params": params, "latency_ms": ms, "simulated": True,
                                                "ok": result.get("ok", True), "result_summary": _summarise(tool, result)})
        result["_latency_ms"] = ms
        return result

    def _decision(self, tool: str, allowed: bool, reason: str, **kw: Any) -> None:
        audit.log(self.call_id, "policy_decision", {"tool": tool, "allowed": allowed, "reason": reason, **kw})


def _summarise(tool: str, r: dict[str, Any]) -> dict[str, Any]:
    """What goes in the audit trail: outcome + counts, not balances or transaction details."""
    if tool in ("block_card", "unblock_card", "set_debit_controls"):
        return {k: r.get(k) for k in ("ok", "status", "reason", "reference", "controls", "last4") if k in r}
    if tool == "get_transactions":
        return {"returned": len(r.get("transactions", []))}
    if tool == "list_accounts":
        return {"accounts": len(r.get("accounts", []))}
    if tool == "relationship_summary":
        return {"products": {k: r.get(k) for k in ("savings_accounts", "fd_count", "loan_count", "credit_cards", "debit_cards")}}
    key = next((k for k in ("fds", "loans", "cards") if k in r), None)
    return {"records": len(r.get(key, [])) if key else None}
