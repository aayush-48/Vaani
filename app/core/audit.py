"""Audit trail + reporting database (SQLite; swap for RDS Postgres on AWS).

Every interaction gets a unique call_id. Every event (turns, recognised intent,
language switches, policy decisions, system calls, confirmations, outcomes, errors,
escalations) is appended to `events`, hash-chained per call so tampering is
detectable (`verify_chain`). Sensitive values are redacted before writing:
OTPs, keypad digits and phone numbers are never stored in clear.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from app.config import settings

_lock = threading.Lock()
_listeners: dict[str, list] = {}


def subscribe(call_id: str, callback) -> None:
    """callback(event_dict) is called for every new audit event of this call (live control room)."""
    _listeners.setdefault(call_id, []).append(callback)


def unsubscribe(call_id: str) -> None:
    _listeners.pop(call_id, None)

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
  call_id TEXT PRIMARY KEY, started_at TEXT, ended_at TEXT, channel TEXT, ani_masked TEXT, cif TEXT,
  auth_level INTEGER DEFAULT 0, languages TEXT, lang_switches INTEGER DEFAULT 0, intents TEXT,
  outcome TEXT, resolved INTEGER, escalated INTEGER DEFAULT 0, department TEXT, escalation_reason TEXT,
  turns INTEGER DEFAULT 0, nlu_fallbacks INTEGER DEFAULT 0, clarifications INTEGER DEFAULT 0, errors INTEGER DEFAULT 0,
  avg_turn_ms INTEGER, p95_turn_ms INTEGER, first_response_ms INTEGER, csat INTEGER, summary TEXT, unresolved_need TEXT
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, call_id TEXT, seq INTEGER, ts TEXT, type TEXT, payload TEXT, prev_hash TEXT, hash TEXT
);
CREATE INDEX IF NOT EXISTS ix_events_call ON events(call_id, seq);
CREATE TABLE IF NOT EXISTS handoffs (
  handoff_id TEXT PRIMARY KEY, call_id TEXT, created_at TEXT, department TEXT, reason TEXT, status TEXT,
  context TEXT, accepted_by TEXT, accepted_at TEXT
);
CREATE TABLE IF NOT EXISTS caller_memory (
  id INTEGER PRIMARY KEY AUTOINCREMENT, cif TEXT, call_id TEXT, created_at TEXT, summary TEXT,
  open_items TEXT, outcome TEXT, language TEXT
);
CREATE INDEX IF NOT EXISTS ix_mem_cif ON caller_memory(cif, created_at);
"""


def _conn() -> sqlite3.Connection:
    settings.ops_db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(settings.ops_db, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def init() -> None:
    with _conn() as con:
        con.executescript(SCHEMA)


def mask_phone(p: str | None) -> str | None:
    if not p:
        return None
    d = re.sub(r"\D", "", p)
    return ("X" * max(0, len(d) - 4)) + d[-4:] if d else None


_SECRET_KEYS = {"otp", "otp_value", "pin", "cvv", "password", "dtmf", "digits", "mobile", "ani"}


def redact(obj: Any) -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k.lower() in _SECRET_KEYS:
                out[k] = mask_phone(str(v)) if k.lower() in ("mobile", "ani") and v else "[REDACTED]"
            else:
                out[k] = redact(v)
        return out
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        s = re.sub(r"\b(\d{10,})\b", lambda m: mask_phone(m.group(1)), obj)
        return s
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()
    return obj


def _json(obj: Any) -> str:
    return json.dumps(redact(obj), ensure_ascii=False, default=str, sort_keys=True)


def new_call(channel: str, ani: str | None) -> str:
    call_id = f"CALL-{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6].upper()}"
    with _lock, _conn() as con:
        con.execute("INSERT INTO calls (call_id, started_at, channel, ani_masked, languages, intents) VALUES (?,?,?,?,?,?)",
                    (call_id, datetime.now().isoformat(timespec="milliseconds"), channel, mask_phone(ani), "[]", "[]"))
    log(call_id, "call_started", {"channel": channel, "ani": ani})
    return call_id


def log(call_id: str, etype: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    payload_s = _json(payload or {})
    ts = datetime.now().isoformat(timespec="milliseconds")
    with _lock, _conn() as con:
        row = con.execute("SELECT seq, hash FROM events WHERE call_id=? ORDER BY seq DESC LIMIT 1", (call_id,)).fetchone()
        seq = (row["seq"] + 1) if row else 1
        prev = row["hash"] if row else "GENESIS"
        h = hashlib.sha256(f"{prev}|{call_id}|{seq}|{ts}|{etype}|{payload_s}".encode()).hexdigest()
        con.execute("INSERT INTO events (call_id, seq, ts, type, payload, prev_hash, hash) VALUES (?,?,?,?,?,?,?)",
                    (call_id, seq, ts, etype, payload_s, prev, h))
    ev = {"call_id": call_id, "seq": seq, "ts": ts, "type": etype, "payload": json.loads(payload_s), "hash": h[:12]}
    for cb in list(_listeners.get(call_id, [])):
        try:
            cb(ev)
        except Exception:  # noqa: BLE001
            pass
    return ev


def update_call(call_id: str, **fields: Any) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    vals = [json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v for v in fields.values()]
    with _lock, _conn() as con:
        con.execute(f"UPDATE calls SET {cols} WHERE call_id=?", (*vals, call_id))


def get_call(call_id: str) -> dict[str, Any] | None:
    with _conn() as con:
        c = con.execute("SELECT * FROM calls WHERE call_id=?", (call_id,)).fetchone()
        if not c:
            return None
        ev = con.execute("SELECT seq, ts, type, payload, prev_hash, hash FROM events WHERE call_id=? ORDER BY seq", (call_id,)).fetchall()
    d = dict(c)
    d["events"] = [{**dict(e), "payload": json.loads(e["payload"])} for e in ev]
    d["chain_valid"] = verify_chain(call_id)
    return d


def verify_chain(call_id: str) -> bool:
    with _conn() as con:
        ev = con.execute("SELECT * FROM events WHERE call_id=? ORDER BY seq", (call_id,)).fetchall()
    prev = "GENESIS"
    for e in ev:
        h = hashlib.sha256(f"{prev}|{call_id}|{e['seq']}|{e['ts']}|{e['type']}|{e['payload']}".encode()).hexdigest()
        if e["prev_hash"] != prev or e["hash"] != h:
            return False
        prev = e["hash"]
    return True


def list_calls(limit: int = 50) -> list[dict[str, Any]]:
    with _conn() as con:
        return [dict(r) for r in con.execute("SELECT * FROM calls ORDER BY started_at DESC LIMIT ?", (limit,))]


# ---------------------------------------------------------------------------
# handoffs
# ---------------------------------------------------------------------------

def create_handoff(call_id: str, department: str, reason: str, context: dict[str, Any]) -> str:
    hid = f"HO-{uuid.uuid4().hex[:8].upper()}"
    with _lock, _conn() as con:
        con.execute("INSERT INTO handoffs VALUES (?,?,?,?,?,?,?,?,?)",
                    (hid, call_id, datetime.now().isoformat(timespec="seconds"), department, reason, "waiting", _json(context), None, None))
    return hid


def list_handoffs(status: str | None = None) -> list[dict[str, Any]]:
    with _conn() as con:
        q = "SELECT * FROM handoffs" + (" WHERE status=?" if status else "") + " ORDER BY created_at DESC LIMIT 50"
        rows = con.execute(q, (status,) if status else ()).fetchall()
    return [{**dict(r), "context": json.loads(r["context"])} for r in rows]


def update_handoff(hid: str, **fields: Any) -> None:
    cols = ", ".join(f"{k}=?" for k in fields)
    with _lock, _conn() as con:
        con.execute(f"UPDATE handoffs SET {cols} WHERE handoff_id=?", (*fields.values(), hid))


# ---------------------------------------------------------------------------
# caller continuity memory (structured summaries, not raw transcripts)
# ---------------------------------------------------------------------------

def save_memory(cif: str, call_id: str, summary: str, open_items: list[dict], outcome: str, language: str) -> None:
    with _lock, _conn() as con:
        con.execute("INSERT INTO caller_memory (cif, call_id, created_at, summary, open_items, outcome, language) VALUES (?,?,?,?,?,?,?)",
                    (cif, call_id, datetime.now().isoformat(timespec="seconds"), summary, _json(open_items), outcome, language))


def recent_memory(cif: str, limit: int = 5, days: int | None = None) -> list[dict[str, Any]]:
    """The caller's last `limit` calls, newest first; with `days`, only calls from that many days back."""
    with _conn() as con:
        if days is None:
            rows = con.execute("SELECT * FROM caller_memory WHERE cif=? ORDER BY created_at DESC LIMIT ?", (cif, limit)).fetchall()
        else:
            since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
            rows = con.execute("SELECT * FROM caller_memory WHERE cif=? AND created_at >= ? ORDER BY created_at DESC LIMIT ?",
                               (cif, since, limit)).fetchall()
    return [{**dict(r), "open_items": json.loads(r["open_items"] or "[]")} for r in rows]


def set_memory_item_status(call_id: str, index: int, status: str) -> None:
    """Close one open issue of an earlier call (e.g. 'dismissed' when the caller says it's not why they're calling)."""
    with _conn() as con:
        row = con.execute("SELECT id, open_items FROM caller_memory WHERE call_id=?", (call_id,)).fetchone()
        if not row:
            return
        items = json.loads(row["open_items"] or "[]")
        if 0 <= index < len(items):
            items[index]["status"] = status
            con.execute("UPDATE caller_memory SET open_items=? WHERE id=?", (_json(items), row["id"]))


# ---------------------------------------------------------------------------
# analytics for the reporting dashboard
# ---------------------------------------------------------------------------

def analytics() -> dict[str, Any]:
    with _conn() as con:
        calls = [dict(r) for r in con.execute("SELECT * FROM calls WHERE ended_at IS NOT NULL")]
        intent_rows = con.execute("SELECT payload FROM events WHERE type='intent'").fetchall()
        kb_nf = con.execute("SELECT payload FROM events WHERE type='kb_answer'").fetchall()
        denies = con.execute("SELECT COUNT(*) FROM events WHERE type='policy_decision' AND payload LIKE '%\"allowed\": false%'").fetchone()[0]
        esc = con.execute("SELECT department, COUNT(*) n FROM calls WHERE escalated=1 GROUP BY department").fetchall()
    n = len(calls)
    by_intent: dict[str, dict[str, int]] = {}
    for r in intent_rows:
        p = json.loads(r["payload"])
        k = p.get("intent", "unknown")
        d = by_intent.setdefault(k, {"count": 0, "fallbacks": 0, "clarify": 0})
        d["count"] += 1
        d["fallbacks"] += int(p.get("source") == "rules" and p.get("fallback_reason") is not None)
    unresolved: dict[str, int] = {}
    for c in calls:
        if c["unresolved_need"]:
            unresolved[c["unresolved_need"]] = unresolved.get(c["unresolved_need"], 0) + 1
    kb_not_found = []
    for r in kb_nf:
        p = json.loads(r["payload"])
        if p.get("method") == "not_found":
            kb_not_found.append(p.get("question", ""))
    langs: dict[str, int] = {}
    for c in calls:
        for l in json.loads(c["languages"] or "[]"):
            langs[l] = langs.get(l, 0) + 1
    csats = [c["csat"] for c in calls if c["csat"]]
    friction = []
    for c in calls:
        score = (c["clarifications"] or 0) + 2 * (c["nlu_fallbacks"] or 0) + 3 * (c["errors"] or 0) + (4 if c["escalated"] else 0)
        friction.append({"call_id": c["call_id"], "intents": json.loads(c["intents"] or "[]"), "friction": score, "outcome": c["outcome"]})
    friction.sort(key=lambda x: -x["friction"])
    turn_ms = [c["avg_turn_ms"] for c in calls if c["avg_turn_ms"]]
    return {
        "calls": n,
        "containment_rate": round(sum(1 for c in calls if not c["escalated"]) / n, 3) if n else None,
        "resolution_rate": round(sum(1 for c in calls if c["resolved"]) / n, 3) if n else None,
        "escalations_by_department": {r["department"]: r["n"] for r in esc},
        "avg_csat": round(sum(csats) / len(csats), 2) if csats else None,
        "csat_responses": len(csats),
        "languages": langs,
        "calls_with_language_switch": sum(1 for c in calls if (c["lang_switches"] or 0) > 0),
        "avg_turn_ms": int(sum(turn_ms) / len(turn_ms)) if turn_ms else None,
        "intents": by_intent,
        "unresolved_needs": dict(sorted(unresolved.items(), key=lambda x: -x[1])),
        "kb_questions_not_found": kb_not_found[-20:],
        "policy_denials": denies,
        "high_friction_calls": friction[:10],
    }
