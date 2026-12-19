"""One live call over a WebSocket: audio in -> VAD -> STT -> dialogue -> TTS -> audio out.

Wire protocol (browser <-> server)
  client -> server  binary : PCM16 mono 16 kHz caller audio (any chunk size)
                    json   : {"type":"start","ani":..,"mode":"voice|text"} | {"type":"dtmf","digits":"3257"}
                             | {"type":"text","text":".."} | {"type":"playback_done"} | {"type":"hangup"}
  server -> client  binary : 0x01 + WAV  (agent speech clip)   |  0x02 + PCM16 16 kHz (human-agent audio stream)
                    json   : call | transcript | agent | speak | stop_audio | sms | transfer | event | metrics | end

Barge-in: if the caller talks over agent audio (sustained, loud, voiced speech; see
app/voice/vad.py), playback is stopped and the pending speech is cancelled. Echo of the agent's
own voice is ignored, and if an interruption turns out to be noise (STT finds no words) the
agent resumes from the sentence it was cut off in. The client reports each finished clip
({"type":"clip_done"}) so the server knows exactly which sentences were heard. Latency masking: if the brain takes longer
than FILLER_MS, a short pre-synthesised filler ("one moment, let me check") is played.
"""
from __future__ import annotations

import asyncio
import collections
import json
import logging
import re
import time
from typing import Any

from fastapi import WebSocket

from app.config import settings
from app.core import audit
from app.core.dialogue import Conversation, Reply
from app.core.templates import t
from app.providers.stt import BaseSTT, looks_like_noise
from app.providers.tts import BaseTTS, split_sentences
from app.voice.monitor import HUB
from app.voice.vad import Endpointer

log = logging.getLogger("vaani.session")
FILLER_MS = 900
ACK_MS = 700          # if the first clip of a reply isn't synthesised by then, say a short cached acknowledgement
ACKS = {"en": ["Right.", "Okay.", "Got it."], "hi": ["जी।", "जी, ठीक है।"]}   # pre-synthesised at startup (app/main.py)
NO_ACK_START = re.compile(r"^(sorry|i'm sorry|sure|thank|okay|right|got it|माफ़|माफ|जी|धन्यवाद|ठीक)", re.I)
SESSIONS: dict[str, "CallSession"] = {}
# said while the agent is still talking, these are listening noises, not a new request: the answer goes on
BACKCHANNEL = re.compile(r"^(thank you( so much| very much)?|thanks|okay|ok|hmm+|mm+|uh huh|right|alright|achha|accha|acha|theek hai|thik hai|"
                         r"shukriya|dhanyavaad|dhanyawad|धन्यवाद|शुक्रिया|अच्छा|ठीक है|हम्म|ओके)$", re.I)
# asks the agent to carry on with what it was saying when it was cut off
CONTINUE = re.compile(r"^((please|okay|ok|yes|haan|हाँ|हां)\s+)*(continue|go on|carry on|keep going|aage batao|aage bataiye|"
                      r"आगे बताइए|आगे बताओ|आगे बोलिए|जारी रखिए)\b", re.I)   # used with a short-utterance check
MONITOR_ONLY = {"event", "metrics"}     # internal detail: goes to the operations monitor, never to the caller's phone
PHONE_ONLY = {"speak"}                  # browser-speech instructions: only the phone needs them


class CallSession:
    def __init__(self, ws: WebSocket, llm, stt: BaseSTT, tts: BaseTTS):
        self.ws, self.llm, self.stt, self.tts = ws, llm, stt, tts
        self.conv: Conversation | None = None
        self.vad = Endpointer(settings.vad_aggressiveness, end_silence_ms=settings.end_silence_ms,
                              barge_in_ms=settings.barge_in_ms, barge_rms=settings.barge_in_rms)
        # sentences sent to the client but not yet reported played (None = filler clip)
        self.unplayed: collections.deque[str | None] = collections.deque()
        self.unsent: list[str] = []          # sentences of the current reply not yet sent
        self.speaking_lang = "en"
        self.recent_agent_text: collections.deque[str] = collections.deque(maxlen=2)   # for echo detection
        self.interrupted: tuple[str, list[str]] | None = None   # (lang, remaining) after a barge-in
        self.last_cut: tuple[str, list[str]] | None = None      # what the last cut-off reply still had to say ("continue")
        self.speak_task: asyncio.Task | None = None
        self.turn_lock = asyncio.Lock()
        self.human_ws: WebSocket | None = None
        self.human_mode = False
        self.rate = 1.0
        self.closed = False
        self._turn_filler = False
        self._ack_i = 0
        self._send_lock = asyncio.Lock()
        self._state = ""

    # ------------------------------------------------------------------ io helpers
    def _publish(self, obj: dict) -> None:
        if self.conv:
            HUB.publish(self.conv.call_id, obj)

    def _activity(self, state: str) -> None:
        """What is happening on the line right now (caller / thinking / speaking / listening / human)."""
        if state != self._state:
            self._state = state
            self._publish({"type": "activity", "state": state})

    async def send(self, obj: dict) -> None:
        typ = obj.get("type")
        if typ not in PHONE_ONLY:
            self._publish(obj)
        if typ == "speak" or typ == "agent_joined":
            self._activity("human" if typ == "agent_joined" or self.human_mode else "speaking")
        elif typ == "stop_audio":
            self._activity("listening")
        if self.closed or typ in MONITOR_ONLY:
            return
        async with self._send_lock:
            try:
                await self.ws.send_text(json.dumps(obj, ensure_ascii=False, default=str))
            except Exception:  # noqa: BLE001
                self.closed = True

    async def send_bytes(self, data: bytes) -> None:
        if data[:1] == b"\x01":
            self._activity("human" if self.human_mode and self.human_ws else "speaking")
        if self.closed:
            return
        async with self._send_lock:
            try:
                await self.ws.send_bytes(data)
            except Exception:  # noqa: BLE001
                self.closed = True

    # ------------------------------------------------------------------ lifecycle
    async def start(self, ani: str | None, mode: str) -> None:
        self.conv = Conversation(self.llm, channel="voice" if mode == "voice" else "web_text", ani=ani)
        # one SIM can't normally hold two calls: a second live call from the same number may be a spoofed caller ID.
        # Each call still verifies on its own; this flags it for the operations console and the audit trail.
        twins = [cid for cid, s in SESSIONS.items() if ani and getattr(s, "ani", None) == ani and not s.closed]
        self.ani = ani
        SESSIONS[self.conv.call_id] = self
        if twins:
            audit.log(self.conv.call_id, "security", {"event": "concurrent_call_same_number", "other_calls": twins,
                                                      "note": "another live call from this number; each call verifies separately"})
        loop = asyncio.get_running_loop()
        audit.subscribe(self.conv.call_id, lambda ev: loop.call_soon_threadsafe(asyncio.ensure_future, self.send({"type": "event", "event": ev})))
        audit.log(self.conv.call_id, "providers", {"stt": self.stt.name, "llm": self.llm.name if self.llm.available else "rules",
                                                    "tts": self.tts.name, "simulated_bank": True})
        await self.send({"type": "call", "call_id": self.conv.call_id, "providers": {"stt": self.stt.name, "tts": self.tts.name,
                         "llm": self.llm.name if self.llm.available else "rules-only"}, "simulated_bank": True,
                         "ani": f"{ani[:2]}xxxxxx{ani[-2:]}" if ani and len(ani) >= 4 else None, "mode": mode,
                         "started_at": time.time()})
        self._activity("listening")
        await self.speak(self.conv.greeting())

    async def close(self) -> None:
        if self.conv and not self.closed:
            self._publish({"type": "call_closed"})
        if self.conv and not self.conv.ended:
            self.conv.finalize()
        if self.conv:
            audit.unsubscribe(self.conv.call_id)
            SESSIONS.pop(self.conv.call_id, None)
        if self.human_ws:
            try:
                await self.human_ws.send_text(json.dumps({"type": "caller_left"}))
            except Exception:  # noqa: BLE001
                pass
        self.closed = True

    @property
    def agent_speaking(self) -> bool:
        """True while the caller's speaker is (or is about to be) playing agent audio."""
        return bool(self.unplayed)

    def _clear_speech(self) -> None:
        self.unplayed.clear()
        self.unsent = []

    # ------------------------------------------------------------------ inbound
    async def on_audio(self, data: bytes) -> None:
        if self.human_mode:
            if self.human_ws:
                try:
                    await self.human_ws.send_bytes(b"\x02" + data)
                except Exception:  # noqa: BLE001
                    pass
            return
        self.vad.agent_speaking = self.agent_speaking
        for ev, pcm in self.vad.feed(data):
            if ev == "barge_in" and self.agent_speaking:
                await self.barge_in()
            elif ev == "speech_start" and not self.agent_speaking:
                self._activity("caller")
            elif ev == "echo":
                log.debug("dropped segment heard during agent playback (echo)")
            elif ev == "utterance":
                asyncio.create_task(self.handle_utterance(pcm, time.perf_counter()))

    async def on_message(self, msg: dict) -> None:
        typ = msg.get("type")
        if typ == "dtmf" and self.conv:
            await self.send({"type": "transcript", "role": "caller", "text": "[keypad: " + "•" * len(msg.get("digits", "")) + "]"})
            asyncio.create_task(self.run_turn(dtmf=str(msg.get("digits", ""))[:12]))
        elif typ == "text" and self.conv:
            text = str(msg.get("text", ""))[:500]
            await self.send({"type": "transcript", "role": "caller", "text": text})
            if self.human_mode and self.human_ws:
                await self.human_ws.send_text(json.dumps({"type": "caller_text", "text": text}, ensure_ascii=False))
            else:
                asyncio.create_task(self.run_turn(text=text))
        elif typ == "clip_done":
            if self.unplayed:
                self.unplayed.popleft()
            if not self.unplayed and not self.unsent:
                self._activity("human" if self.human_mode and self.human_ws else "listening")
        elif typ == "playback_done":   # client audio queue drained
            self.unplayed.clear()
            if not self.unsent:
                self._activity("human" if self.human_mode and self.human_ws else "listening")
        elif typ == "barge_in":   # client-side VAD (used in browser-speech mode)
            if self.agent_speaking:
                await self.barge_in()

    async def barge_in(self) -> None:
        remaining = [s for s in self.unplayed if s] + list(self.unsent)
        self.interrupted = (self.speaking_lang, remaining) if remaining else None
        self.last_cut = self.interrupted or self.last_cut
        if self.speak_task and not self.speak_task.done():
            self.speak_task.cancel()
        self._clear_speech()
        await self.send({"type": "stop_audio"})
        if self.conv:
            audit.log(self.conv.call_id, "barge_in", {"note": "caller interrupted agent speech; playback stopped"})

    async def handle_utterance(self, pcm: bytes, t_end: float) -> None:
        if not self.conv or self.conv.ended:
            return
        if not self.stt.available:
            await self.send({"type": "notice", "text": "No speech-to-text provider configured: please type."})
            return
        try:
            # the rating in a Hindi call is one Hindi word ("पाँच"), which Whisper alone tends to write as English ("Pachi")
            hint = "hi" if self.conv.stage == "csat" and self.conv.lang.reply_lang == "hi" else None
            res = await (self.stt.transcribe(pcm, language=hint) if hint else self.stt.transcribe(pcm))
        except Exception as e:  # noqa: BLE001
            audit.log(self.conv.call_id, "error", {"where": "stt", "error": repr(e)[:200]})
            lang = self.conv.lang.reply_lang
            # the service refused or failed: say so (once per outage), not "I didn't catch that" over and over
            err = repr(e)
            busy = any(x in err for x in ("429", "Too Many", "Timeout", "500 ", "502 ", "503 ", "504 "))
            self._stt_failures = getattr(self, "_stt_failures", 0) + 1
            if busy or self._stt_failures >= 2:
                # tell the caller once, then only every third failed attempt, so the line isn't a loop of apologies
                if self._stt_failures == 1 or self._stt_failures % 3 == 0 or not busy and self._stt_failures == 2:
                    await self.speak(Reply(lang=lang, texts=[t("stt_busy", lang)]))
                return
            await self.speak(Reply(lang=lang, texts=[t("not_understood", lang)]))
            return
        self._stt_failures = 0
        text = res.text.strip()
        reason = looks_like_noise(res, len(pcm) / 32000, agent_text=" ".join(self.recent_agent_text))
        if reason:
            audit.log(self.conv.call_id, "stt_discarded", {"reason": reason, "confidence": res.confidence,
                                                           "avg_logprob": res.avg_logprob, "audio_s": round(len(pcm) / 32000, 2)})
            await self.resume_interrupted()
            if not self.agent_speaking:
                self._activity("listening")
            return
        bare = re.sub(r"[^\w\s\u0900-\u097f]", " ", text).strip().lower()
        bare = re.sub(r"\s+", " ", bare)
        talking = bool(self.speak_task and not self.speak_task.done()) or bool(self.unplayed) or bool(self.unsent)
        if BACKCHANNEL.match(bare) and (talking or self.interrupted) and self.conv.stage not in ("confirm", "csat"):
            # "thank you" / "okay" while the answer is still being read out: keep reading, don't start a new turn
            audit.log(self.conv.call_id, "backchannel_ignored", {"text": text[:60], "agent_was": "speaking" if talking else "interrupted"})
            await self.send({"type": "transcript", "role": "caller", "text": text, "lang": res.language, "stt_ms": res.latency_ms})
            await self.resume_interrupted()
            return
        shown = "[sensitive input redacted]" if self.conv.stage in ("auth_otp",) and any(c.isdigit() for c in text) else text
        await self.send({"type": "transcript", "role": "caller", "text": shown, "lang": res.language, "stt_ms": res.latency_ms})
        await self.run_turn(text=text, stt_lang=res.language, stt_meta={"provider": res.provider, "latency_ms": res.latency_ms,
                                                                         "language": res.language, "confidence": res.confidence,
                                                                         "avg_logprob": res.avg_logprob},
                            t_end=t_end, stt_ms=res.latency_ms)

    async def resume_interrupted(self) -> None:
        """A barge-in turned out to be noise: finish what the agent was saying."""
        if not self.interrupted or not self.conv or self.conv.ended:
            return
        lang, remaining = self.interrupted
        self.interrupted = None
        audit.log(self.conv.call_id, "resumed", {"note": "interruption was noise; agent resumed speaking",
                                                 "sentences": len(remaining)})
        async with self.turn_lock:
            await self.speak(Reply(lang=lang, texts=remaining), announce=False)

    # ------------------------------------------------------------------ turn
    async def run_turn(self, text: str = "", dtmf: str | None = None, stt_lang: str | None = None,
                       stt_meta: dict | None = None, t_end: float | None = None, stt_ms: int = 0) -> None:
        if not self.conv:
            return
        if (text or dtmf) and self.speak_task and not self.speak_task.done():
            # the caller has moved on while the last answer is still being voiced: stop preparing it now,
            # rather than making this turn wait until every remaining sentence has been synthesised
            remaining = [x for x in self.unplayed if x] + list(self.unsent)
            if remaining:
                self.last_cut = (self.speaking_lang, remaining)
            self.speak_task.cancel()
        async with self.turn_lock:
            t_end = t_end or time.perf_counter()
            self.interrupted = None
            self._activity("thinking")
            if self.speak_task and not self.speak_task.done() or self.unplayed:
                remaining = [x for x in self.unplayed if x] + list(self.unsent)
                if remaining:
                    self.last_cut = (self.speaking_lang, remaining)
                if self.speak_task:
                    self.speak_task.cancel()
                self._clear_speech()
                await self.send({"type": "stop_audio", "silent": True})
            bare = re.sub(r"[^\w\s\u0900-\u097f]", " ", text or "").strip().lower()
            if text and self.last_cut and CONTINUE.match(re.sub(r"\s+", " ", bare)) and len(bare.split()) <= 6:
                # "continue": finish the answer that was cut off instead of treating it as a new question
                lang, rest = self.last_cut
                self.last_cut = None
                audit.log(self.conv.call_id, "resumed", {"note": "caller asked to continue", "sentences": len(rest)})
                first_audio_ms = await self.speak(Reply(lang=lang, texts=rest), t_end=t_end, announce=False)
                audit.log(self.conv.call_id, "latency", {"stt_ms": stt_ms, "brain_ms": 0, "tts_first_ms": first_audio_ms.get("tts_ms"),
                                                         "end_of_speech_to_first_audio_ms": first_audio_ms.get("e2e_ms"), "filler": False})
                return
            brain = asyncio.create_task(self.conv.handle_turn(text=text, dtmf=dtmf, stt_lang=stt_lang, stt_meta=stt_meta))
            filler_sent = self._turn_filler = False
            done, _ = await asyncio.wait({brain}, timeout=FILLER_MS / 1000)
            if not done:
                filler_sent = self._turn_filler = True
                await self.play_filler(self.conv.lang.reply_lang)
            reply = await brain
            if self.tts.name == "none":
                self._activity("listening")
            brain_ms = reply.meta.get("processing_ms", 0)
            self.last_cut = None
            first_audio_ms = await self.speak(reply, t_end=t_end)
            metrics = {"stt_ms": stt_ms, "brain_ms": brain_ms, "tts_first_ms": first_audio_ms.get("tts_ms"),
                       "end_of_speech_to_first_audio_ms": first_audio_ms.get("e2e_ms"), "filler": filler_sent}
            await self.send({"type": "metrics", **metrics})
            audit.log(self.conv.call_id, "latency", metrics)

    async def play_filler(self, lang: str) -> None:
        if self.tts.client_side or self.tts.name == "none":
            self.unplayed.append(None)
            await self.send({"type": "speak", "text": t("filler_check", lang), "lang": lang, "filler": True})
            return
        a = await self.tts.speak(t("filler_check", lang), lang, self.rate)
        if a.wav:
            self.unplayed.append(None)
            await self.send_bytes(b"\x01" + a.wav)

    async def speak(self, reply: Reply, t_end: float | None = None, announce: bool = True) -> dict:
        """Send the reply text + actions, then stream speech sentence by sentence (cancellable)."""
        out: dict[str, Any] = {}
        for a in reply.actions:
            if a.get("type") == "speech_rate":
                self.rate = float(a.get("rate", 1.0))
        if announce:
            await self.send({"type": "agent", "text": reply.text, "lang": reply.lang, "expect": reply.expect,
                         "meta": {k: v for k, v in reply.meta.items() if k in ("stage", "auth_level", "intent", "processing_ms", "nlu_source")}})
        for a in reply.actions:
            if a.get("type") == "simulated_sms":
                await self.send({"type": "sms", "text": a["text"]})
            elif a.get("type") == "transfer":
                await self.send({"type": "transfer", "department": a["department"], "handoff_id": a["handoff_id"]})
        speak_coro = self._speak_audio(reply, t_end, out)
        self.speak_task = asyncio.create_task(speak_coro)
        try:
            await self.speak_task
        except asyncio.CancelledError:
            pass
        if any(a.get("type") == "transfer" for a in reply.actions):
            self.human_mode = True
        if reply.end_call:
            await self.send({"type": "end"})
            await self.close()
        return out

    async def _speak_audio(self, reply: Reply, t_end: float | None, out: dict) -> None:
        if self.tts.name == "none":
            return
        self.speaking_lang = reply.lang
        self.recent_agent_text.append(reply.text)
        self.unsent = split_sentences(reply.text)
        first = True
        while self.unsent:
            sentence = self.unsent[0]
            if self.tts.client_side:
                from app.providers.tts import to_speech_text
                self.unsent.pop(0)
                self.unplayed.append(sentence)
                await self.send({"type": "speak", "text": to_speech_text(sentence, reply.lang, "browser"), "lang": reply.lang, "rate": self.rate})
                if first and t_end:
                    out["e2e_ms"] = int((time.perf_counter() - t_end) * 1000)
                first = False
                continue
            try:
                if first and t_end:
                    audio = await self._synth_with_ack(sentence, reply.lang)
                else:
                    audio = await self.tts.speak(sentence, reply.lang, self.rate)
            except Exception as e:  # noqa: BLE001
                audit.log(self.conv.call_id, "error", {"where": "tts", "error": repr(e)[:200]})
                self.unsent.pop(0)
                self.unplayed.append(sentence)
                await self.send({"type": "speak", "text": sentence, "lang": reply.lang})
                continue
            self.unsent.pop(0)
            if audio.wav:
                self.unplayed.append(sentence)
                await self.send_bytes(b"\x01" + audio.wav)
                if first:
                    out["tts_ms"] = audio.latency_ms
                    if t_end:
                        out["e2e_ms"] = int((time.perf_counter() - t_end) * 1000)
                    first = False

    async def _synth_with_ack(self, sentence: str, lang: str):
        """First clip of a reply: if synthesis is slow, fill the gap with a cached "Right." / "जी।"
        (as human agents do) instead of silence."""
        job = asyncio.ensure_future(self.tts.speak(sentence, lang, self.rate))
        try:
            done, _ = await asyncio.wait({job}, timeout=ACK_MS / 1000)
            if not done and not self._turn_filler and not NO_ACK_START.match(sentence.strip()):
                options = ACKS.get(lang, ACKS["en"])
                ack = self.tts.cached(options[self._ack_i % len(options)], lang, self.rate)   # never synthesise here
                self._ack_i += 1
                if ack and ack.wav:
                    self.unplayed.append(None)
                    await self.send_bytes(b"\x01" + ack.wav)
            return await job
        finally:
            if not job.done():
                job.cancel()

    # ------------------------------------------------------------------ human agent bridge
    async def attach_human(self, ws: WebSocket) -> None:
        self.human_ws = ws
        self.human_mode = True
        lang = self.conv.lang.reply_lang if self.conv else "en"
        audit.log(self.conv.call_id, "human_joined", {})
        await self.send({"type": "agent_joined"})
        await self.speak(Reply(lang=lang, texts=[t("agent_joined", lang)]))

    async def human_audio(self, data: bytes) -> None:
        await self.send_bytes(b"\x02" + data)

    async def human_text(self, text: str) -> None:
        await self.send({"type": "transcript", "role": "human_agent", "text": text})
        lang = self.conv.lang.reply_lang if self.conv else "en"
        if self.tts.name != "none":
            await self.speak(Reply(lang=lang, texts=[text]), announce=False)