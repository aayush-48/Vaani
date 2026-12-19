"""Central configuration. Every model provider is chosen here, so moving from the
open-source/laptop setup to the AWS sandbox is a change of environment variables only."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _load_dotenv() -> None:
    """Tiny .env reader (no extra dependency). Existing env vars win. Supports inline # comments."""
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if v[:1] in ('"', "'") and v[1:].find(v[0]) >= 0:
            v = v[1:1 + v[1:].find(v[0])]
        else:
            v = "" if v.startswith("#") else v.split(" #", 1)[0].split("\t#", 1)[0].strip()
        os.environ.setdefault(k.strip(), v)


_load_dotenv()


@dataclass
class Settings:
    # ---- demo clock -------------------------------------------------------
    # The dummy transactions run until 31-Dec-2026, so the simulated bank's
    # "today" is pinned to keep "yesterday" / "last 7 days" meaningful.
    as_of_date: date = field(default_factory=lambda: date.fromisoformat(_env("AS_OF_DATE", "2026-12-31")))

    # ---- persona ------------------------------------------------------------
    agent_name: str = _env("AGENT_NAME", "Vaani")
    bank_name: str = "AU Small Finance Bank"

    # ---- LLM (OpenAI-compatible: Groq / OpenRouter / Ollama / vLLM / Bedrock) --
    llm_provider: str = _env("LLM_PROVIDER", "openai_compat")  # openai_compat | bedrock | none
    llm_base_url: str = _env("LLM_BASE_URL", "https://api.groq.com/openai/v1")
    llm_api_key: str = _env("LLM_API_KEY", "")
    llm_model: str = _env("LLM_MODEL", "openai/gpt-oss-20b")
    llm_timeout_s: float = float(_env("LLM_TIMEOUT_S", "8"))
    bank_timeout_s: float = float(_env("BANK_TIMEOUT_S", "6"))   # a bank lookup slower than this is treated as unavailable
    bedrock_model: str = _env("BEDROCK_MODEL", "openai.gpt-oss-20b-1:0")

    # ---- STT ------------------------------------------------------------------
    stt_provider: str = _env("STT_PROVIDER", "openai_compat")  # openai_compat | faster_whisper | aws_transcribe | none
    stt_base_url: str = _env("STT_BASE_URL", "https://api.groq.com/openai/v1")
    stt_api_key: str = _env("STT_API_KEY") or _env("LLM_API_KEY")
    stt_model: str = _env("STT_MODEL", "whisper-large-v3-turbo")
    faster_whisper_size: str = _env("FASTER_WHISPER_SIZE", "small")

    # ---- TTS ------------------------------------------------------------------
    tts_provider: str = _env("TTS_PROVIDER", "kokoro")  # kokoro | polly | browser | none
    kokoro_voice_en: str = _env("KOKORO_VOICE_EN", "hf_alpha")
    kokoro_voice_hi: str = _env("KOKORO_VOICE_HI", "hf_alpha")
    polly_voice: str = _env("POLLY_VOICE", "Kajal")

    aws_region: str = _env("AWS_REGION", "ap-south-1")

    # ---- voice loop -------------------------------------------------------------
    vad_aggressiveness: int = int(_env("VAD_AGGRESSIVENESS", "2"))
    end_silence_ms: int = int(_env("END_SILENCE_MS", "700"))
    # caller must talk over the agent for this long, above this loudness (PCM16 RMS), to interrupt it
    continuity_days: int = int(_env("CONTINUITY_DAYS", "7"))   # repeat caller: follow up issues from calls this recent
    barge_in_ms: int = int(_env("BARGE_IN_MS", "400"))
    barge_in_rms: float = float(_env("BARGE_IN_RMS", "1000"))

    # ---- storage ------------------------------------------------------------------
    bank_db: Path = DATA / "bank.sqlite"
    ops_db: Path = Path(_env("OPS_DB", str(DATA / "ops.sqlite")))
    kb_chunks: Path = DATA / "kb" / "kb_chunks.json"
    rates_json: Path = DATA / "kb" / "rates.json"

    # ---- policy ---------------------------------------------------------------------
    max_auth_attempts: int = 3
    otp_ttl_s: int = 180
    show_demo_otp: bool = _env("SHOW_DEMO_OTP", "1") == "1"  # shows the simulated SMS on the demo "phone"


settings = Settings()