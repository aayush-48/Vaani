"""Build-time step: download Kokoro weights, voices and the English G2P model into the image, then
synthesise Vaani's fixed phrases and save them, so a fresh container is ready in seconds instead of
spending minutes on CPU (which also makes Cloud Run refuse new calls).  python -m scripts.warm_kokoro"""
import asyncio
import time

from app.providers.tts import KokoroTTS
from app.voice.prewarm import CACHE_FILE, cache_tag, prewarm_items


async def main() -> None:
    tts = KokoroTTS()
    t0 = time.perf_counter()
    n = await tts.prewarm(prewarm_items())
    saved = tts.save_cache(CACHE_FILE, cache_tag(tts.name))
    print(f"kokoro ok: {n} clips synthesised in {time.perf_counter() - t0:.0f} s, {saved} saved to {CACHE_FILE}")


asyncio.run(main())
