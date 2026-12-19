"""Speech-to-text providers. All take 16 kHz mono PCM16 bytes of one caller utterance
and return text plus the detected language. No language is forced: the language is
detected per utterance, which is what makes mid-call switching work.

- openai_compat : any OpenAI-compatible /audio/transcriptions endpoint (e.g. Groq serving
                  open-weights Whisper large-v3-turbo, or a local faster-whisper server such as speaches)
- faster_whisper: local CPU inference (pip install faster-whisper); 'small' is usable on a laptop CPU
- aws_transcribe: Amazon Transcribe streaming with automatic multi-language identification (en-IN, hi-IN)
- none          : no audio; use typed input
"""
from __future__ import annotations

import asyncio
import io
import logging
import re
import time
import wave
from dataclasses import dataclass

import httpx

from app.config import settings

log = logging.getLogger("vaani.stt")

# Vocabulary hint: a short natural sentence biases recognition towards product names
# (e.g. "Zenith Plus" instead of "Zainab's plus"). Keep it short and free of keyword lists:
# Whisper tends to "hear" prompt words in silence or noise if the prompt is a word list.
PROMPT = "A customer is calling AU Small Finance Bank about their account, FD, loan, or Zenith Plus credit card."


@dataclass
class STTResult:
    text: str
    language: str | None
    latency_ms: int
    confidence: float | None = None      # 1 - max(no_speech_prob) when the provider reports it
    provider: str = ""
    avg_logprob: float | None = None     # mean token log-probability when reported (low = unsure)


def pcm_to_wav(pcm: bytes, sr: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm)
    return buf.getvalue()


class BaseSTT:
    name = "none"

    @property
    def available(self) -> bool:
        return False

    async def transcribe(self, pcm: bytes, language: str | None = None) -> STTResult:
        return STTResult("", None, 0, provider=self.name)


class OpenAICompatSTT(BaseSTT):
    name = "openai_compat"

    def __init__(self) -> None:
        self.client = httpx.AsyncClient(base_url=settings.stt_base_url.rstrip("/"), timeout=15)

    @property
    def available(self) -> bool:
        local = any(h in settings.stt_base_url for h in ("localhost", "127.0.0.1"))
        return bool(settings.stt_api_key or local)

    async def transcribe(self, pcm: bytes, language: str | None = None) -> STTResult:
        t0 = time.perf_counter()
        files = {"file": ("utterance.wav", pcm_to_wav(pcm), "audio/wav")}
        data = {"model": settings.stt_model, "response_format": "verbose_json", "prompt": PROMPT, "temperature": "0"}
        if language:   # a hint for one-word answers ("पाँच") that Whisper otherwise writes as English words
            data["language"] = language
        headers = {"Authorization": f"Bearer {settings.stt_api_key}"} if settings.stt_api_key else {}
        r = await self.client.post("/audio/transcriptions", files=files, data=data, headers=headers)
        r.raise_for_status()
        j = r.json()
        segs = j.get("segments") or []
        conf, alp = None, None
        if segs:
            nsp = [s.get("no_speech_prob", 0) for s in segs]
            conf = 1 - max(nsp) if nsp else None
            lps = [s["avg_logprob"] for s in segs if s.get("avg_logprob") is not None]
            alp = sum(lps) / len(lps) if lps else None
        return STTResult((j.get("text") or "").strip(), j.get("language"), int((time.perf_counter() - t0) * 1000), conf, self.name, alp)


class FasterWhisperSTT(BaseSTT):
    name = "faster_whisper"

    def __init__(self) -> None:
        from faster_whisper import WhisperModel  # optional dependency
        self.model = WhisperModel(settings.faster_whisper_size, device="cpu", compute_type="int8")

    @property
    def available(self) -> bool:
        return True

    async def transcribe(self, pcm: bytes, language: str | None = None) -> STTResult:
        import numpy as np
        t0 = time.perf_counter()
        audio = np.frombuffer(pcm, dtype=np.int16).astype("float32") / 32768.0

        def run():
            segs, info = self.model.transcribe(audio, language=None, beam_size=1, initial_prompt=PROMPT, vad_filter=False,
                                               condition_on_previous_text=False)
            segs = list(segs)
            text = " ".join(s.text.strip() for s in segs)
            conf = 1 - max((s.no_speech_prob for s in segs), default=0)
            alp = sum(s.avg_logprob for s in segs) / len(segs) if segs else None
            return text, info.language, conf, alp
        text, lang, conf, alp = await asyncio.to_thread(run)
        return STTResult(text.strip(), lang, int((time.perf_counter() - t0) * 1000), conf, self.name, alp)


class AWSTranscribeSTT(BaseSTT):
    """Amazon Transcribe streaming with multi-language identification.
    Requires `pip install amazon-transcribe` and AWS credentials (IAM role on the sandbox).
    Not exercised in this repository's automated tests (no AWS access in CI); verify on the sandbox."""
    name = "aws_transcribe"

    @property
    def available(self) -> bool:
        return True

    async def transcribe(self, pcm: bytes, language: str | None = None) -> STTResult:
        from amazon_transcribe.client import TranscribeStreamingClient
        from amazon_transcribe.handlers import TranscriptResultStreamHandler
        t0 = time.perf_counter()
        client = TranscribeStreamingClient(region=settings.aws_region)
        stream = await client.start_stream_transcription(
            media_sample_rate_hz=16000, media_encoding="pcm",
            identify_multiple_languages=True, language_options=["en-IN", "hi-IN"], preferred_language="en-IN",
        )
        parts: list[str] = []
        langs: list[str] = []

        class Handler(TranscriptResultStreamHandler):
            async def handle_transcript_event(self, event):
                for res in event.transcript.results:
                    if not res.is_partial and res.alternatives:
                        parts.append(res.alternatives[0].transcript)
                        if getattr(res, "language_code", None):
                            langs.append(res.language_code)

        async def feed():
            for i in range(0, len(pcm), 3200):
                await stream.input_stream.send_audio_event(audio_chunk=pcm[i:i + 3200])
            await stream.input_stream.end_stream()
        await asyncio.gather(feed(), Handler(stream.output_stream).handle_events())
        lang = (langs[-1] if langs else None)
        return STTResult(" ".join(parts).strip(), lang[:2] if lang else None, int((time.perf_counter() - t0) * 1000), None, self.name)


KNOWN_HALLUCINATIONS = {"thank you", "thanks for watching", "thank you for watching", "bye", "you", "subscribe",
                        "धन्यवाद", "शुक्रिया"}


def _words(s: str) -> list[str]:
    return re.findall(r"[\w\u0900-\u097F]+", s.lower())


def overlap_ratio(text: str, reference: str) -> float:
    """Share of `text`'s words that also occur in `reference` (0..1)."""
    w = _words(text)
    if not w:
        return 0.0
    ref = set(_words(reference))
    return sum(1 for x in w if x in ref) / len(w)


_PROMPT_WORDS = set(_words(PROMPT))


def looks_like_noise(res: STTResult, audio_seconds: float, agent_text: str = "") -> str | None:
    """Reason to discard a transcript that is probably not real caller speech, else None.

    agent_text: what the agent was saying recently; a transcript that mostly repeats it is
    the agent's own voice picked up by the caller's mic (echo)."""
    text = res.text.strip().strip(".!?।,").lower()
    words = len(text.split())
    if not text:
        return "empty"
    if res.confidence is not None and res.confidence < 0.4:
        return "no_speech_probability_high"
    if res.avg_logprob is not None and res.avg_logprob < -1.0 and words <= 4:
        return "low_confidence_short"
    if res.avg_logprob is not None and res.avg_logprob < -1.3:
        return "low_confidence"
    # Whisper on noise, room speech or echo can write fluent nonsense that loops one phrase
    # ("I'm going to take care of the phone number" x4): repeated 3-word runs are the tell
    ws = _words(text)
    grams = [tuple(ws[i:i + 3]) for i in range(len(ws) - 2)]
    if len(ws) >= 12 and grams and max(grams.count(g) for g in set(grams)) >= 3:
        return "repetition_loop"
    if res.avg_logprob is not None and res.avg_logprob < -1.0 and len(ws) >= 12 and len(set(ws)) / len(ws) < 0.6:
        return "unsure_and_repetitive"
    # Whisper "transcribes" its own prompt when it hears noise
    if words >= 3 and overlap_ratio(text, PROMPT) >= 0.6 and len(set(_words(text)) & _PROMPT_WORDS) >= 3:
        return "prompt_echo"
    if agent_text and words >= 3 and overlap_ratio(text, agent_text) >= 0.7:
        return "agent_echo"
    if text in KNOWN_HALLUCINATIONS and audio_seconds < 1.5:
        return "known_hallucination"
    if audio_seconds < 0.6 and words >= 3:
        return "too_many_words_for_audio"
    return None


def make_stt() -> BaseSTT:
    p = settings.stt_provider
    try:
        if p == "openai_compat":
            return OpenAICompatSTT()
        if p == "faster_whisper":
            return FasterWhisperSTT()
        if p == "aws_transcribe":
            return AWSTranscribeSTT()
    except Exception as e:  # noqa: BLE001
        log.warning("STT provider %s unavailable: %s", p, e)
    return BaseSTT()