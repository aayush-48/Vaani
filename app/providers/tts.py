"""Text-to-speech providers. Input is display text; numbers/acronyms are normalised here
(speakify) so every provider says amounts the Indian way. The same persona voice is
used for English and Hindi so a mid-call language switch still sounds like one agent.

- kokoro : open-weights Kokoro-82M on CPU (pip install kokoro soundfile; needs espeak-ng for Hindi)
- polly  : Amazon Polly neural voice Kajal (bilingual hi-IN / en-IN) for the AWS sandbox
- browser: the browser speaks with its built-in speechSynthesis (zero-install demo fallback)
- none   : text only
"""
from __future__ import annotations

import asyncio
import io
import logging
import re
import time
import wave
from dataclasses import dataclass

from app.config import settings
from app.core.numbers import speakify

log = logging.getLogger("vaani.tts")

ACRONYMS_HI = {
    "FD": "एफ़ डी", "FDs": "एफ़ डीज़", "EMI": "ई एम आई", "EMIs": "ई एम आईज़", "ATM": "ए टी एम", "UPI": "यू पी आई", "OTP": "ओ टी पी",
    "PIN": "पिन", "CVV": "सी वी वी", "POS": "पी ओ एस", "GST": "जी एस टी", "AMB": "ए एम बी", "KYC": "के वाई सी", "NEFT": "नेफ़्ट",
    "IMPS": "आई एम पी एस", "RTGS": "आर टी जी एस", "SMS": "एस एम एस", "AU": "ए यू", "BSBDA": "बी एस बी डी ए", "CIF": "सी आई एफ़",
    "PAN": "पैन", "NRI": "एन आर आई", "AQB": "ए क्यू बी", "Zenith+": "ज़ेनिथ प्लस", "SIM-BLK": "", "OK": "ओके",
}


@dataclass
class TTSAudio:
    wav: bytes | None          # None -> client-side speech (browser mode)
    text: str                  # what is spoken
    lang: str
    latency_ms: int


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.?!।])\s+", text.strip())
    return [p for p in parts if p.strip()]


def to_speech_text(display: str, lang: str, provider: str) -> str:
    s = speakify(display, lang)
    s = re.sub(r"SIM-BLK-(\d+)", lambda m: " ".join(m.group(1)), s)  # reference numbers digit by digit
    if lang == "hi" and provider in ("kokoro",):
        for k, v in ACRONYMS_HI.items():
            s = re.sub(rf"(?<![\w]){re.escape(k)}(?![\w])", v, s)
    return s


def _wav(samples_int16: bytes, sr: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(samples_int16)
    return buf.getvalue()


class BaseTTS:
    name = "none"
    client_side = False

    async def synth(self, text: str, lang: str, rate: float = 1.0) -> TTSAudio:
        return TTSAudio(None, to_speech_text(text, lang, self.name), lang, 0)


class BrowserTTS(BaseTTS):
    name = "browser"
    client_side = True


class KokoroTTS(BaseTTS):
    name = "kokoro"

    def __init__(self) -> None:
        from kokoro import KPipeline  # optional dependency
        self._pipes = {"hi": KPipeline(lang_code="h"), "en": KPipeline(lang_code="b")}

    async def synth(self, text: str, lang: str, rate: float = 1.0) -> TTSAudio:
        import numpy as np
        t0 = time.perf_counter()
        spoken = to_speech_text(text, lang, self.name)
        voice = settings.kokoro_voice_hi if lang == "hi" else settings.kokoro_voice_en
        pipe = self._pipes["hi" if lang == "hi" else "en"]

        def run():
            chunks = [audio for _, _, audio in pipe(spoken, voice=voice, speed=rate)]
            a = np.concatenate([np.asarray(c, dtype="float32") for c in chunks]) if chunks else np.zeros(1, dtype="float32")
            return (np.clip(a, -1, 1) * 32767).astype("<i2").tobytes()
        pcm = await asyncio.to_thread(run)
        return TTSAudio(_wav(pcm, 24000), spoken, lang, int((time.perf_counter() - t0) * 1000))


class PollyTTS(BaseTTS):
    name = "polly"

    def __init__(self) -> None:
        import boto3
        self.client = boto3.client("polly", region_name=settings.aws_region)

    async def synth(self, text: str, lang: str, rate: float = 1.0) -> TTSAudio:
        t0 = time.perf_counter()
        spoken = to_speech_text(text, lang, self.name)
        ssml = f'<speak><prosody rate="{int(rate * 100)}%">{_xml(spoken)}</prosody></speak>'

        def run():
            r = self.client.synthesize_speech(Text=ssml, TextType="ssml", VoiceId=settings.polly_voice, Engine="neural",
                                              LanguageCode="hi-IN" if lang == "hi" else "en-IN", OutputFormat="pcm", SampleRate="16000")
            return r["AudioStream"].read()
        pcm = await asyncio.to_thread(run)
        return TTSAudio(_wav(pcm, 16000), spoken, lang, int((time.perf_counter() - t0) * 1000))


def _xml(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def make_tts() -> BaseTTS:
    p = settings.tts_provider
    try:
        if p == "kokoro":
            return KokoroTTS()
        if p == "polly":
            return PollyTTS()
        if p == "browser":
            return BrowserTTS()
    except Exception as e:  # noqa: BLE001
        log.warning("TTS provider %s unavailable (%s); falling back to browser speech", p, e)
        return BrowserTTS()
    return BaseTTS()
