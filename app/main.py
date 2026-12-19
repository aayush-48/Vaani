"""Vaani - multilingual inbound voice agent (AUreka UC3). FastAPI application.

Run:  uvicorn app.main:app --host 0.0.0.0 --port 8000
Pages: /            caller's phone (what a customer sees: nothing but the call)
       /monitor     Vaani operations console: every live call, transcript, decisions, latency
       /agent       human-agent desk (warm transfers with context)
       /dashboard   reporting & analytics
       /audit/<id>  audit trail viewer for one call
"""
from __future__ import annotations

import asyncio
import base64
import hmac
import json
import logging
import os
import time
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.config import ROOT, settings
from app.core import audit
from app.mockbank import bank
from app.providers.llm import make_llm
from app.providers.stt import make_stt
from app.providers.tts import make_tts
from app.voice.monitor import HUB
from app.voice.session import SESSIONS, CallSession

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("vaani")

app = FastAPI(title="Vaani - AU Bank multilingual inbound voice agent (prototype)")
STATIC = ROOT / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def _no_stale_ui(request, call_next):  # noqa: ANN001
    """Pages and their scripts change together: make the browser revalidate them so an old cached
    app.js never runs against a new page (cheap: unchanged files still answer 304)."""
    if request.url.path.startswith(STAFF_PREFIXES) and not _staff_ok(request.headers.get("authorization")):
        return Response("Staff login required", status_code=401, headers={"WWW-Authenticate": 'Basic realm="Vaani staff"'})
    resp = await call_next(request)
    if request.url.path.startswith("/static/") or not request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp

LLM = make_llm()
STT = make_stt()
TTS = make_tts()
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
# Staff pages (console, agent desk, reports, audit) and their APIs ask for a login when CONSOLE_PASSWORD is
# set, e.g. on a public deployment. The caller's phone (/, /ws/call) stays open.
CONSOLE_USER = os.environ.get("CONSOLE_USER", "staff")
CONSOLE_PASSWORD = os.environ.get("CONSOLE_PASSWORD", "")
STAFF_PREFIXES = ("/monitor", "/agent", "/dashboard", "/audit", "/api/calls", "/api/analytics", "/api/handoffs",
                  "/api/admin", "/ws/monitor", "/ws/agent")


def _staff_ok(authorization: str | None) -> bool:
    if not CONSOLE_PASSWORD:
        return True
    if not authorization or not authorization.lower().startswith("basic "):
        return False
    try:
        user, _, pw = base64.b64decode(authorization[6:]).decode().partition(":")
    except Exception:  # noqa: BLE001
        return False
    return hmac.compare_digest(user, CONSOLE_USER) & hmac.compare_digest(pw, CONSOLE_PASSWORD)


async def _prewarm_tts() -> None:
    """Load the clips baked into the image, then synthesise any fixed phrase still missing."""
    from app.voice.prewarm import CACHE_FILE, cache_tag, prewarm_items
    loaded = TTS.load_cache(CACHE_FILE, cache_tag(TTS.name)) if not TTS.client_side else 0
    t0 = time.perf_counter()
    if not TTS.client_side and TTS.name != "none":
        # run the model once per language: the first synthesis loads the phonemiser and is several times slower,
        # and with every fixed phrase already in the cache that would otherwise land on a caller's first answer
        for text, lang in (("Your balance is ready, thank you for waiting.", "en"), ("आपका बैलेंस तैयार है, धन्यवाद।", "hi")):
            try:
                a = await TTS.synth(text, lang)
                log.info("TTS warm-up (%s): %d ms", lang, a.latency_ms)
            except Exception as e:  # noqa: BLE001
                log.warning("TTS warm-up failed (%s): %s", lang, e)
    n = await TTS.prewarm(prewarm_items())
    log.info("TTS cache warmed: %d clips loaded from the image, %d synthesised in %.1f s", loaded, n, time.perf_counter() - t0)


@app.on_event("startup")
async def _startup() -> None:
    if not settings.bank_db.exists():
        raise RuntimeError("Simulated bank DB missing: run `python -m scripts.load_bank` first.")
    audit.init()
    log.info("providers: LLM=%s (%s) STT=%s (%s) TTS=%s", LLM.name, "on" if LLM.available else "off -> rules",
             STT.name, "on" if STT.available else "off -> typed input", TTS.name)
    asyncio.get_running_loop().create_task(_prewarm_tts())   # acks first, so they're ready within seconds


def _page(name: str) -> FileResponse:
    return FileResponse(STATIC / name)


@app.get("/")
def index():
    return _page("index.html")


@app.get("/monitor")
def monitor_page():
    return _page("monitor.html")


@app.get("/agent")
def agent_page():
    return _page("agent.html")


@app.get("/dashboard")
def dashboard_page():
    return _page("dashboard.html")


@app.get("/audit/{call_id}")
def audit_page(call_id: str):
    return _page("audit.html")


# ---------------------------------------------------------------------------- API
@app.get("/api/health")
def health():
    return {"ok": True, "simulated_bank": True, "as_of_date": settings.as_of_date.isoformat(),
            "providers": {"llm": {"name": LLM.name, "available": LLM.available, "model": settings.llm_model if LLM.available else None},
                          "stt": {"name": STT.name, "available": STT.available}, "tts": {"name": TTS.name, "client_side": TTS.client_side}}}


DEMO_CIFS = ["CIF100001", "CIF100050", "CIF100012", "CIF100007", "CIF100002", "CIF100004"]


@app.get("/api/demo/customers")
def demo_customers():
    """Synthetic customers for the softphone's caller-ID picker (demo only; data is the organiser's dummy data)."""
    import sqlite3
    con = sqlite3.connect(settings.bank_db)
    con.row_factory = sqlite3.Row
    out = []
    for cif in DEMO_CIFS:
        c = con.execute("SELECT * FROM customers WHERE cif=?", (cif,)).fetchone()
        if not c:
            continue
        n_acct = con.execute("SELECT COUNT(*) FROM accounts WHERE cif=?", (cif,)).fetchone()[0]
        out.append({"name": c["name"], "mobile": c["mobile"], "hint_last4": c["debit_last4"] or c["cc_last4"],
                    "products": {"savings_accounts": n_acct, "fd": c["fd_balance"] is not None, "loan": c["loan_balance"] is not None,
                                 "debit_card": bool(c["debit_last4"]), "credit_card": c["cc_type"] or bool(c["cc_last4"])}})
    return {"simulated": True, "customers": out}


@app.get("/api/calls")
def calls(limit: int = 50):
    return audit.list_calls(limit)


@app.get("/api/calls/{call_id}")
def call_detail(call_id: str):
    c = audit.get_call(call_id)
    if not c:
        raise HTTPException(404, "unknown call")
    return c


@app.get("/api/analytics")
def analytics():
    return audit.analytics()


@app.get("/api/handoffs")
def handoffs(status: str | None = None):
    return audit.list_handoffs(status)


def _admin(key: str | None) -> None:
    if ADMIN_KEY and key != ADMIN_KEY:
        raise HTTPException(403, "admin key required")


@app.post("/api/admin/failure")
def set_failure(body: dict, x_admin_key: str | None = Header(default=None)):
    """Failure injection for the demo: {"force_fail": true} / {"delay_ms": 2500} / {"fail_rate": 0.3}."""
    _admin(x_admin_key)
    bank.FAILURES.force_fail = bool(body.get("force_fail", False))
    bank.FAILURES.delay_ms = int(body.get("delay_ms", 0))
    bank.FAILURES.fail_rate = float(body.get("fail_rate", 0.0))
    return {"failure_injection": bank.FAILURES.__dict__}


@app.post("/api/admin/reset")
def reset(x_admin_key: str | None = Header(default=None)):
    _admin(x_admin_key)
    bank.reset_runtime_state()
    bank.FAILURES.force_fail, bank.FAILURES.delay_ms, bank.FAILURES.fail_rate = False, 0, 0.0
    return {"ok": True}


# ---------------------------------------------------------------------------- websockets
@app.websocket("/ws/call")
async def ws_call(ws: WebSocket):
    await ws.accept()
    session = CallSession(ws, LLM, STT, TTS)
    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                await session.on_audio(msg["bytes"])
            elif msg.get("text"):
                data = json.loads(msg["text"])
                if data.get("type") == "start" and not session.conv:
                    ani = "".join(ch for ch in str(data.get("ani") or "") if ch.isdigit())[-10:] or None
                    await session.start(ani, data.get("mode", "voice"))
                elif data.get("type") == "hangup":
                    break
                else:
                    await session.on_message(data)
    except WebSocketDisconnect:
        pass
    finally:
        await session.close()


@app.websocket("/ws/monitor")
async def ws_monitor(ws: WebSocket):
    """Read-only feed of every call for the operations console."""
    if not _staff_ok(ws.headers.get("authorization")):
        await ws.close(code=4401)
        return
    await ws.accept()
    await HUB.serve(ws)


@app.websocket("/ws/agent/{call_id}")
async def ws_agent(ws: WebSocket, call_id: str):
    if not _staff_ok(ws.headers.get("authorization")):
        await ws.close(code=4401)
        return
    await ws.accept()
    session = SESSIONS.get(call_id)
    if not session:
        await ws.send_text(json.dumps({"type": "error", "text": "Call is no longer active."}))
        await ws.close()
        return
    for h in audit.list_handoffs("waiting"):
        if h["call_id"] == call_id:
            from datetime import datetime
            audit.update_handoff(h["handoff_id"], status="accepted", accepted_by="agent-desk", accepted_at=datetime.now().isoformat(timespec="seconds"))
    await ws.send_text(json.dumps({"type": "joined", "call_id": call_id}))
    await session.attach_human(ws)
    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                await session.human_audio(msg["bytes"])
            elif msg.get("text"):
                data = json.loads(msg["text"])
                if data.get("type") == "text":
                    await session.human_text(str(data.get("text", ""))[:500])
                elif data.get("type") == "end_call":
                    await session.send({"type": "end"})
                    await session.close()
                    break
    except WebSocketDisconnect:
        pass
    finally:
        session.human_ws = None


@app.exception_handler(RuntimeError)
async def _rt(request, exc):  # noqa: ANN001
    return JSONResponse({"error": str(exc)}, status_code=500)
