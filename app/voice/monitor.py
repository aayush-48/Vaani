"""Operations monitor: lets the /monitor page watch every live call without being part of it.

The caller's phone only receives what a phone would (speech, captions, SMS). Everything else -
decisions, audit events, latency, verification level - is published here. Each call keeps a short
history so a console that opens mid-call can catch up. Each watcher has its own queue and writer
task, so a slow or closed console never delays a call.
"""
from __future__ import annotations

import asyncio
import collections
import json
import logging
import re
import time

from fastapi import WebSocket

log = logging.getLogger("vaani.monitor")
HISTORY_MAX = 600
ENDED_KEEP = 12          # finished calls a newly opened console still sees


class MonitorHub:
    def __init__(self) -> None:
        self.watchers: dict[WebSocket, asyncio.Queue] = {}
        self.history: "collections.OrderedDict[str, collections.deque]" = collections.OrderedDict()
        self.ended: collections.deque[str] = collections.deque()
        self.activity: dict[str, dict] = {}   # latest line state per call
        self.opening: dict[str, dict] = {}    # each call's first message (who, how), kept outside the capped history

    def publish(self, call_id: str, obj: dict) -> None:
        msg = {**obj, "call_id": call_id, "ts": round(time.time(), 3)}
        if msg.get("type") == "sms":                       # operators never see one-time passwords
            msg["text"] = re.sub(r"\d{4,}", lambda m: "•" * len(m.group()), str(msg.get("text", "")))
        hist = self.history.setdefault(call_id, collections.deque(maxlen=HISTORY_MAX))
        if msg.get("type") == "activity":
            self.activity[call_id] = msg
        elif msg.get("type") == "call":
            self.opening[call_id] = msg
        else:
            hist.append(msg)
        if msg.get("type") == "call_closed":
            self.ended.append(call_id)
            self.activity.pop(call_id, None)
            while len(self.ended) > ENDED_KEEP:
                old = self.ended.popleft()
                self.history.pop(old, None)
                self.opening.pop(old, None)
        text = json.dumps(msg, ensure_ascii=False, default=str)
        for q in list(self.watchers.values()):
            if q.qsize() < 2000:
                q.put_nowait(text)

    async def serve(self, ws: WebSocket) -> None:
        q: asyncio.Queue = asyncio.Queue()
        for call_id, hist in list(self.history.items()):   # catch up on calls already in progress
            first = [self.opening[call_id]] if call_id in self.opening else []
            last = [self.activity[call_id]] if call_id in self.activity else []
            for msg in first + list(hist) + last:
                q.put_nowait(json.dumps(msg, ensure_ascii=False, default=str))
        q.put_nowait(json.dumps({"type": "synced"}))
        self.watchers[ws] = q

        async def writer() -> None:
            while True:
                await ws.send_text(await q.get())

        task = asyncio.create_task(writer())
        try:
            while True:
                msg = await ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
        except Exception:  # noqa: BLE001
            pass
        finally:
            self.watchers.pop(ws, None)
            task.cancel()


HUB = MonitorHub()
