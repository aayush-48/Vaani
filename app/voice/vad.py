"""Endpointing and barge-in detection on 16 kHz PCM16 20 ms frames (WebRTC VAD).

Emits:
  ("speech_start", None)          caller started talking (used for barge-in)
  ("utterance", pcm_bytes)        caller finished an utterance (silence >= end_silence_ms)
"""
from __future__ import annotations

import collections

import webrtcvad

FRAME_MS = 20
FRAME_BYTES = 16000 * 2 * FRAME_MS // 1000  # 640


class Endpointer:
    def __init__(self, aggressiveness: int = 2, start_ms: int = 200, end_silence_ms: int = 700,
                 preroll_ms: int = 300, max_utterance_ms: int = 20000, min_utterance_ms: int = 400):
        self.vad = webrtcvad.Vad(aggressiveness)
        self.start_frames = start_ms // FRAME_MS
        self.end_frames = end_silence_ms // FRAME_MS
        self.max_frames = max_utterance_ms // FRAME_MS
        self.min_frames = min_utterance_ms // FRAME_MS
        self.preroll: collections.deque[bytes] = collections.deque(maxlen=preroll_ms // FRAME_MS)
        self.window: collections.deque[bool] = collections.deque(maxlen=self.start_frames + 4)
        self.in_speech = False
        self.buf: list[bytes] = []
        self.silence = 0
        self.voiced_in_utt = 0
        self._partial = b""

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
            if not self.in_speech:
                self.preroll.append(frame)
                self.window.append(voiced)
                if sum(self.window) >= self.start_frames:
                    self.in_speech = True
                    self.buf = list(self.preroll)
                    self.silence = 0
                    self.voiced_in_utt = sum(self.window)
                    events.append(("speech_start", None))
            else:
                self.buf.append(frame)
                if voiced:
                    self.silence = 0
                    self.voiced_in_utt += 1
                else:
                    self.silence += 1
                if self.silence >= self.end_frames or len(self.buf) >= self.max_frames:
                    pcm = b"".join(self.buf[: len(self.buf) - max(0, self.silence - 5)])
                    if self.voiced_in_utt >= self.min_frames:
                        events.append(("utterance", pcm))
                    else:
                        events.append(("noise", None))
                    self.reset()
        return events

    def reset(self) -> None:
        self.in_speech = False
        self.buf = []
        self.silence = 0
        self.voiced_in_utt = 0
        self.window.clear()
        self.preroll.clear()