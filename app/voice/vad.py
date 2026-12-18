"""Endpointing and barge-in detection on 16 kHz PCM16 20 ms frames (WebRTC VAD).

Emits:
  ("speech_start", None)          caller started talking
  ("barge_in", None)              caller is *really* talking over the agent: sustained, loud,
                                  voiced speech (>= barge_in_ms above barge_rms) while the agent
                                  is speaking. Echo of the agent's own voice and short noises
                                  do not qualify.
  ("utterance", pcm_bytes)        caller finished an utterance (silence >= end_silence_ms)
  ("noise", None)                 a segment too short to be speech
  ("echo", None)                  a segment overlapping agent playback that never
                                  qualified as barge-in: almost always the agent's own voice
                                  leaking from the speakers into the mic, so it is dropped.

The session sets `agent_speaking` before each feed() so the detector knows whether the
caller's mic may contain agent playback.
"""
from __future__ import annotations

import collections
import math
from array import array

import webrtcvad

FRAME_MS = 20
FRAME_BYTES = 16000 * 2 * FRAME_MS // 1000  # 640


def frame_rms(frame: bytes) -> float:
    a = array("h")
    a.frombytes(frame)
    if not a:
        return 0.0
    return math.sqrt(sum(s * s for s in a) / len(a))


class Endpointer:
    def __init__(self, aggressiveness: int = 2, start_ms: int = 200, end_silence_ms: int = 700,
                 preroll_ms: int = 300, max_utterance_ms: int = 20000, min_utterance_ms: int = 400,
                 barge_in_ms: int = 400, barge_rms: float = 1000.0):
        self.vad = webrtcvad.Vad(aggressiveness)
        self.start_frames = start_ms // FRAME_MS
        self.end_frames = end_silence_ms // FRAME_MS
        self.max_frames = max_utterance_ms // FRAME_MS
        self.min_frames = min_utterance_ms // FRAME_MS
        self.barge_frames = max(1, barge_in_ms // FRAME_MS)
        self.barge_rms = barge_rms
        self.preroll: collections.deque[bytes] = collections.deque(maxlen=preroll_ms // FRAME_MS)
        self.window: collections.deque[bool] = collections.deque(maxlen=self.start_frames + 4)
        self.loud_window: collections.deque[bool] = collections.deque(maxlen=self.start_frames + 4)
        self.agent_speaking = False
        self._partial = b""
        self.reset()

    def feed(self, data: bytes) -> list[tuple[str, bytes | None]]:
        events: list[tuple[str, bytes | None]] = []
        data = self._partial + data
        n = len(data) // FRAME_BYTES * FRAME_BYTES
        self._partial = data[n:]
        for i in range(0, n, FRAME_BYTES):
            frame = data[i:i + FRAME_BYTES]
            try:
                voiced = self.vad.is_speech(frame, 16000)
            except Exception:  # noqa: BLE001
                voiced = False
            loud = voiced and frame_rms(frame) >= self.barge_rms
            if not self.in_speech:
                self.preroll.append(frame)
                self.window.append(voiced)
                self.loud_window.append(loud)
                if sum(self.window) >= self.start_frames:
                    self.in_speech = True
                    self.buf = list(self.preroll)
                    self.silence = 0
                    self.voiced_in_utt = sum(self.window)
                    self.during_agent = self.agent_speaking
                    self.loud_run = sum(self.loud_window)
                    events.append(("speech_start", None))
                    continue
            else:
                self.buf.append(frame)
                if voiced:
                    self.silence = 0
                    self.voiced_in_utt += 1
                    if not self.agent_speaking:
                        self.voiced_after_agent += 1
                else:
                    self.silence += 1
            if self.in_speech:
                if self.agent_speaking and not self.during_agent and not self.barged:
                    # agent started talking while this segment was open (e.g. background noise
                    # kept it alive through the reply wait): from now on the agent's echo is in
                    # the buffer, so the segment must earn a barge-in like any other
                    self.during_agent = True
                    self.voiced_after_agent = 0
                    self.loud_run = 0
                if self.during_agent and not self.barged and self.agent_speaking:
                    # count loud voiced frames; unvoiced frames decay the count so isolated
                    # loud blips (a cough, a door) do not add up to a barge-in
                    if loud:
                        self.loud_run += 1
                    elif not voiced:
                        self.loud_run = max(0, self.loud_run - 1)
                    if self.loud_run >= self.barge_frames:
                        self.barged = True
                        events.append(("barge_in", None))
                if self.silence >= self.end_frames or len(self.buf) >= self.max_frames:
                    events.append(self._finish())
                    self.reset()
        return events

    def _finish(self) -> tuple[str, bytes | None]:
        if self.voiced_in_utt < self.min_frames:
            return ("noise", None)
        if self.during_agent and not self.barged and self.voiced_after_agent < self.min_frames:
            return ("echo", None)
        pcm = b"".join(self.buf[: len(self.buf) - max(0, self.silence - 5)])
        return ("utterance", pcm)

    def reset(self) -> None:
        self.in_speech = False
        self.buf: list[bytes] = []
        self.silence = 0
        self.voiced_in_utt = 0
        self.voiced_after_agent = 0
        self.during_agent = False
        self.barged = False
        self.loud_run = 0
        self.window.clear()
        self.loud_window.clear()
        self.preroll.clear()
