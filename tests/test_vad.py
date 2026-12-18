"""Barge-in / echo behaviour of the endpointer, on synthetic voiced audio."""
import math
from array import array

from app.voice.vad import FRAME_BYTES, Endpointer


def voiced(ms: int, amp: float) -> bytes:
    """Speech-like signal: 150 Hz glottal pulse train with harmonics, syllable-rate modulation."""
    n = 16 * ms
    out = array("h")
    for i in range(n):
        t = i / 16000
        env = 0.6 + 0.4 * math.sin(2 * math.pi * 4 * t)
        s = sum(math.sin(2 * math.pi * 150 * k * t) / k for k in range(1, 12))
        out.append(int(max(-32767, min(32767, amp * env * s / 2))))
    return out.tobytes()


def silence(ms: int) -> bytes:
    return b"\x00\x00" * 16 * ms


def run(ep: Endpointer, pcm: bytes) -> list[str]:
    evs = []
    for i in range(0, len(pcm), FRAME_BYTES):
        evs += [e for e, _ in ep.feed(pcm[i:i + FRAME_BYTES])]
    return evs


def test_signal_is_detected_as_speech():
    assert "utterance" in run(Endpointer(), voiced(1000, 8000) + silence(1000))


def test_quiet_echo_during_agent_speech_does_not_barge_in_and_is_dropped():
    ep = Endpointer(barge_in_ms=400, barge_rms=1000)
    ep.agent_speaking = True
    evs = run(ep, voiced(1500, 2000) + silence(1000))
    assert "barge_in" not in evs
    assert "echo" in evs and "utterance" not in evs


def test_short_loud_blip_does_not_barge_in():
    ep = Endpointer(barge_in_ms=400, barge_rms=1000)
    ep.agent_speaking = True
    assert "barge_in" not in run(ep, voiced(250, 8000) + silence(1000))


def test_sustained_loud_speech_barges_in_and_is_transcribed():
    ep = Endpointer(barge_in_ms=400, barge_rms=1000)
    ep.agent_speaking = True
    evs = run(ep, voiced(1200, 8000) + silence(1000))
    assert evs.count("barge_in") == 1
    assert "utterance" in evs


def test_normal_speech_when_agent_silent_is_unaffected_by_loudness_gate():
    ep = Endpointer(barge_in_ms=400, barge_rms=1000)
    evs = run(ep, voiced(1000, 2000) + silence(1000))
    assert "utterance" in evs and "barge_in" not in evs


def test_segment_open_when_agent_starts_speaking_must_qualify_as_barge_in():
    """Noise keeps a segment open through the reply wait, then the agent's echo joins it."""
    ep = Endpointer(barge_in_ms=400, barge_rms=1000)
    evs = run(ep, voiced(600, 2000))          # segment opens while the agent is silent
    ep.agent_speaking = True
    evs += run(ep, voiced(2000, 2000) + silence(1000))   # quiet echo of the reply
    assert "utterance" not in evs and "barge_in" not in evs
    assert "echo" in evs
