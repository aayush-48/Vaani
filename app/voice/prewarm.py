"""The fixed phrases Vaani says often (greeting, prompts, acknowledgements), synthesised ahead of time.

Used at startup (app/main.py) and at image build time (scripts/warm_kokoro.py), which saves the clips
to TTS_CACHE_FILE so a fresh container doesn't spend minutes re-synthesising them."""
from __future__ import annotations

from app.config import ROOT, settings

CACHE_FILE = ROOT / "data" / "tts_cache.pkl"
PREWARM_KEYS = ["greeting", "disclosure", "auth_needed", "auth_ask_name", "auth_name_again", "auth_ask_last4", "auth_ask_mobile",
                "otp_sent", "otp_ok", "anything_else", "how_help", "not_understood", "not_understood_offer_transfer", "filler_check",
                "csat_ask", "csat_retry", "still_temp_blocked", "clarify_stuck", "csat_thanks", "savings_offer_higher", "savings_offer_other", "rates_as_of", "profile_dependent",
                "auth_name_retry", "welcome_back", "goodbye"]


def prewarm_items() -> list[tuple[str, str]]:
    from app.core.templates import t
    from app.voice.session import ACKS
    items: list[tuple[str, str]] = [(a, lang) for lang, acks in ACKS.items() for a in acks]   # acks first
    for key in PREWARM_KEYS:
        for lang in ("en", "hi"):
            try:
                items.append((t(key, lang, bank=settings.bank_name, agent=settings.agent_name), lang))
            except (KeyError, IndexError):
                pass     # templates with placeholders can't be prepared in advance
    return items


def cache_tag(tts_name: str) -> str:
    """Clips are only reused by the same engine and voices."""
    return f"{tts_name}|{settings.kokoro_voice_en}|{settings.kokoro_voice_hi}"
