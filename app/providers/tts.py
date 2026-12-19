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
import os
import threading
import time
import wave
from collections import OrderedDict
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


def split_sentences(text: str, long_chars: int = 70, first_chars: int = 45) -> list[str]:
    """Split a reply into speech clips. CPU TTS time grows with clip length, so long sentences are
    split at ';' and then at ', ', and the first clip is kept especially short: the caller hears
    the start of the answer sooner, and the rest is synthesised while it plays."""
    out: list[str] = []
    for p in re.split(r"(?<=[.?!।])\s+", text.strip()):
        if p.strip():
            out += _split_long(p, first_chars if not out else long_chars)
    return out


def _split_long(p: str, limit: int, min_piece: int = 20) -> list[str]:
    if len(p) <= limit:
        return [p]
    res: list[str] = []
    for q in (x for x in re.split(r"(?<=;)\s+", p) if x.strip()):
        if len(q) <= limit:
            res.append(q)
            continue
        buf = ""
        for c in re.split(r"(?<=,)\s+", q):     # ", " only: "₹1,24,987" has no space and stays whole
            buf = f"{buf} {c}".strip() if buf else c
            if len(buf) >= min_piece:
                res.append(buf)
                buf = ""
        if buf:
            if res:
                res[-1] += " " + buf
            else:
                res.append(buf)
    return res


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
    CACHE_MAX = 400

    async def synth(self, text: str, lang: str, rate: float = 1.0) -> TTSAudio:
        return TTSAudio(None, to_speech_text(text, lang, self.name), lang, 0)

    def cached(self, text: str, lang: str, rate: float = 1.0) -> TTSAudio | None:
        """The cached clip for this text, or None (never synthesises)."""
        hit = self.__dict__.get("_cache", {}).get((text, lang, round(rate, 2)))
        return TTSAudio(hit.wav, hit.text, hit.lang, 0) if hit is not None else None

    async def speak(self, text: str, lang: str, rate: float = 1.0, background: bool = False) -> TTSAudio:
        """synth() with an in-memory cache: fixed phrases (prompts, acknowledgements, greeting) are
        synthesised once and then play instantly. Live (non-background) requests pause the prewarm."""
        cache: OrderedDict = self.__dict__.setdefault("_cache", OrderedDict())
        key = (text, lang, round(rate, 2))
        hit = cache.get(key)
        if hit is not None:
            cache.move_to_end(key)
            return TTSAudio(hit.wav, hit.text, hit.lang, 0)
        if not background:
            self._live = self.__dict__.get("_live", 0) + 1
            self._last_live = time.perf_counter()
        try:
            audio = await self.synth(text, lang, rate)
        finally:
            if not background:
                self._live -= 1
        if audio.wav:
            cache[key] = audio
            while len(cache) > self.CACHE_MAX:
                cache.popitem(last=False)
        return audio

    def save_cache(self, path, tag: str) -> int:
        import pickle
        cache = self.__dict__.get("_cache", {})
        rows = [(k, a.wav, a.text, a.lang) for k, a in cache.items() if a.wav]
        with open(path, "wb") as f:
            pickle.dump({"tag": tag, "rows": rows}, f)
        return len(rows)

    def load_cache(self, path, tag: str) -> int:
        """Load clips saved at image build time (our own file); ignored if the engine or voices differ."""
        import pickle
        try:
            with open(path, "rb") as f:
                data = pickle.load(f)
        except FileNotFoundError:
            return 0
        if data.get("tag") != tag:
            log.info("TTS cache file is for %s, not %s: ignored", data.get("tag"), tag)
            return 0
        cache: OrderedDict = self.__dict__.setdefault("_cache", OrderedDict())
        for key, wav, text, lang in data["rows"]:
            cache[tuple(key)] = TTSAudio(wav, text, lang, 0)
        return len(data["rows"])

    async def prewarm(self, texts: list[tuple[str, str]]) -> int:
        """Synthesise (text, lang) pairs into the cache in the background; returns how many."""
        if self.client_side or self.name == "none":
            return 0
        n = 0
        for text, lang in texts:
            # the first clip of a reply is split shorter, so prepare both splits of each sentence
            pieces = list(dict.fromkeys(split_sentences(text) + [p for sent in re.split(r"(?<=[.?!।])\s+", text.strip())
                                                                  if sent.strip() for p in _split_long(sent, 70)]))
            for piece in pieces:
                # give way to calls: wait while a live synthesis runs or happened in the last 3 s
                if self.cached(piece, lang) is not None:
                    continue
                while self.__dict__.get("_live", 0) or time.perf_counter() - self.__dict__.get("_last_live", 0) < 3:
                    await asyncio.sleep(0.25)
                try:
                    await self.speak(piece, lang, background=True)
                    n += 1
                except Exception as e:  # noqa: BLE001
                    log.debug("prewarm failed for %r: %s", piece, e)
        return n


class BrowserTTS(BaseTTS):
    name = "browser"
    client_side = True


class KokoroTTS(BaseTTS):
    name = "kokoro"

    def __init__(self) -> None:
        from kokoro import KPipeline  # optional dependency
        import torch
        # in a container the CPU count torch sees can be the host's, not the 2 vCPUs we get: too many threads thrash
        n = int(os.getenv("TTS_THREADS", "0") or 0)
        if n > 0:
            torch.set_num_threads(n)
        log.info("Kokoro TTS: torch using %d threads", torch.get_num_threads())
        self._pipes = {"hi": KPipeline(lang_code="h"), "en": KPipeline(lang_code="b")}
        self._lock = threading.Lock()   # one synthesis at a time (live turns and background prewarm share the model)

    async def synth(self, text: str, lang: str, rate: float = 1.0) -> TTSAudio:
        import numpy as np
        t0 = time.perf_counter()
        spoken = to_speech_text(text, lang, self.name)
        voice = settings.kokoro_voice_hi if lang == "hi" else settings.kokoro_voice_en
        pipe = self._pipes["hi" if lang == "hi" else "en"]

        stop = threading.Event()   # set when the caller interrupts: queued work for a cancelled reply is skipped

        def run():
            with self._lock:
                if stop.is_set():
                    return b""
                chunks = []
                for _, _, audio in pipe(spoken, voice=voice, speed=rate):
                    chunks.append(audio)
                    if stop.is_set():
                        break
            a = np.concatenate([np.asarray(c, dtype="float32") for c in chunks]) if chunks else np.zeros(1, dtype="float32")
            return (np.clip(a, -1, 1) * 32767).astype("<i2").tobytes()
        try:
            pcm = await asyncio.to_thread(run)
        except asyncio.CancelledError:
            stop.set()
            raise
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
