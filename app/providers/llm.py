"""LLM provider abstraction.

- openai_compat: any OpenAI-compatible /chat/completions endpoint. Covers hosted
  open-weights APIs (e.g. Groq serving gpt-oss), local Ollama / vLLM, and Bedrock's
  OpenAI-compatible endpoint.
- bedrock: AWS Bedrock Converse API via boto3 (final-day AWS sandbox).
- none: no LLM; the agent runs on the deterministic rule parser.

The LLM never receives customer identifiers, full numbers or credentials; it is used
only to interpret what the caller said and to phrase answers from approved text.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass

import httpx

from app.config import settings

log = logging.getLogger("vaani.llm")


@dataclass
class LLMReply:
    text: str
    latency_ms: int
    tokens_in: int = 0
    tokens_out: int = 0
    provider: str = ""


class LLMUnavailable(Exception):
    pass


class BaseLLM:
    name = "none"

    @property
    def available(self) -> bool:
        return False

    async def chat(self, messages: list[dict], json_mode: bool = False, max_tokens: int = 400, temperature: float = 0.1) -> LLMReply:
        raise LLMUnavailable("no LLM configured")


class OpenAICompatLLM(BaseLLM):
    name = "openai_compat"

    def __init__(self) -> None:
        self.client = httpx.AsyncClient(base_url=settings.llm_base_url.rstrip("/"), timeout=settings.llm_timeout_s)

    @property
    def available(self) -> bool:
        local = any(h in settings.llm_base_url for h in ("localhost", "127.0.0.1", "0.0.0.0"))
        return bool(settings.llm_api_key or local)

    async def chat(self, messages, json_mode=False, max_tokens=400, temperature=0.1) -> LLMReply:
        body = {"model": settings.llm_model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        if "gpt-oss" in settings.llm_model:
            body["reasoning_effort"] = "low"  # keep voice latency down; ignored by servers that don't support it
        headers = {"Authorization": f"Bearer {settings.llm_api_key}"} if settings.llm_api_key else {}
        t0 = time.perf_counter()
        try:
            r = await self.client.post("/chat/completions", json=body, headers=headers)
            if r.status_code == 400 and ("reasoning_effort" in r.text or "response_format" in r.text):
                body.pop("reasoning_effort", None)
                body.pop("response_format", None)
                r = await self.client.post("/chat/completions", json=body, headers=headers)
            r.raise_for_status()
        except (httpx.HTTPError, httpx.TimeoutException) as e:
            raise LLMUnavailable(str(e)) from e
        data = r.json()
        msg = data["choices"][0]["message"]
        usage = data.get("usage") or {}
        return LLMReply(msg.get("content") or "", int((time.perf_counter() - t0) * 1000),
                        usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0), self.name)


class BedrockLLM(BaseLLM):
    name = "bedrock"

    def __init__(self) -> None:
        import boto3  # only needed on AWS
        self.client = boto3.client("bedrock-runtime", region_name=settings.aws_region)

    @property
    def available(self) -> bool:
        return True

    async def chat(self, messages, json_mode=False, max_tokens=400, temperature=0.1) -> LLMReply:
        system = [{"text": m["content"]} for m in messages if m["role"] == "system"]
        conv = [{"role": m["role"], "content": [{"text": m["content"]}]} for m in messages if m["role"] != "system"]
        t0 = time.perf_counter()

        def call():
            return self.client.converse(modelId=settings.bedrock_model, system=system, messages=conv,
                                        inferenceConfig={"maxTokens": max_tokens, "temperature": temperature})
        try:
            resp = await asyncio.wait_for(asyncio.to_thread(call), timeout=settings.llm_timeout_s)
        except Exception as e:  # noqa: BLE001
            raise LLMUnavailable(str(e)) from e
        parts = resp["output"]["message"]["content"]
        text = "".join(p.get("text", "") for p in parts)
        u = resp.get("usage", {})
        return LLMReply(text, int((time.perf_counter() - t0) * 1000), u.get("inputTokens", 0), u.get("outputTokens", 0), self.name)


def make_llm() -> BaseLLM:
    p = settings.llm_provider
    try:
        if p == "openai_compat":
            return OpenAICompatLLM()
        if p == "bedrock":
            return BedrockLLM()
    except Exception as e:  # noqa: BLE001
        log.warning("LLM provider %s failed to initialise: %s", p, e)
    return BaseLLM()


def parse_json(text: str) -> dict:
    """Tolerant JSON extraction (models sometimes wrap JSON in prose or code fences)."""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise ValueError("no JSON object in reply")
    return json.loads(text[start:end + 1])
