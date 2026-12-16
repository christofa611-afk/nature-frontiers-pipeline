"""Thin, provider-agnostic LLM client. Free-tier friendly.

Providers (set providers.llm in config/channel.yaml, or NF_LLM env):
  gemini             Google AI Studio free tier. Env: GEMINI_API_KEY, GEMINI_MODEL
  groq               Groq free tier (OpenAI-compatible). Env: GROQ_API_KEY, GROQ_MODEL
  openai_compatible  Any OpenAI-compatible endpoint, e.g. a local Ollama.
                     Env: LLM_BASE_URL, LLM_API_KEY, LLM_MODEL

Free tiers change often and are rate limited; calls retry with backoff.
"""
from __future__ import annotations

import json
import os
import re
import time

import requests

from . import config


class LLMError(RuntimeError):
    pass


def _provider() -> str:
    return os.environ.get("NF_LLM") or config.channel()["providers"]["llm"]


def complete(prompt: str, system: str = "", temperature: float = 0.8, max_tokens: int = 8192,
             json_mode: bool = False) -> str:
    if config.dry_run():
        from .dryrun import fake_llm
        return fake_llm(prompt, system)
    provider = _provider()
    for attempt in range(6):
        try:
            if provider == "gemini":
                return _gemini(prompt, system, temperature, max_tokens, json_mode)
            if provider == "groq":
                return _openai_compat(
                    "https://api.groq.com/openai/v1",
                    os.environ["GROQ_API_KEY"],
                    os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"),
                    prompt, system, temperature, max_tokens,
                )
            if provider == "openai_compatible":
                return _openai_compat(
                    os.environ.get("LLM_BASE_URL", "http://localhost:11434/v1"),
                    os.environ.get("LLM_API_KEY", "ollama"),
                    os.environ.get("LLM_MODEL", "llama3.1"),
                    prompt, system, temperature, max_tokens,
                )
            raise LLMError(f"unknown LLM provider {provider!r}")
        except requests.HTTPError as exc:  # 429 / 5xx on free tiers: back off
            code = exc.response.status_code if exc.response is not None else 0
            if code in (429, 500, 502, 503, 504) and attempt < 5:
                time.sleep(min(90, 10 * 2 ** attempt))
                continue
            raise
    raise LLMError("LLM retries exhausted")


def complete_json(prompt: str, system: str = "", **kw) -> dict | list:
    """Ask for JSON and parse it, tolerating ```json fences and trailing prose."""
    kw.setdefault("json_mode", True)
    last = None
    for attempt in range(3):
        text = complete(prompt + "\n\nReturn ONLY valid JSON. No prose, no markdown fences.", system, **kw)
        try:
            return parse_json(text)
        except json.JSONDecodeError as exc:  # malformed or truncated output: ask again, a bit cooler
            last = exc
            print(f"  LLM returned invalid JSON ({exc}); retry {attempt + 1}/2", flush=True)
            kw["temperature"] = min(kw.get("temperature", 0.8), 0.5)
    raise LLMError(f"LLM kept returning invalid JSON: {last}")


def parse_json(text: str):
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1)
    start = min([i for i in (text.find("{"), text.find("[")) if i != -1], default=0)
    end = max(text.rfind("}"), text.rfind("]")) + 1
    return json.loads(text[start:end])


def _gemini(prompt, system, temperature, max_tokens, json_mode=False) -> str:
    model = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
    }
    if json_mode:
        body["generationConfig"]["responseMimeType"] = "application/json"
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    r = requests.post(url, params={"key": os.environ["GEMINI_API_KEY"]}, json=body, timeout=300)
    r.raise_for_status()
    data = r.json()
    try:
        cand = data["candidates"][0]
        if cand.get("finishReason") == "MAX_TOKENS":
            print("  warning: Gemini output hit the token limit", flush=True)
        return "".join(p.get("text", "") for p in cand["content"]["parts"])
    except (KeyError, IndexError) as exc:
        raise LLMError(f"unexpected Gemini response: {json.dumps(data)[:500]}") from exc


def _openai_compat(base, key, model, prompt, system, temperature, max_tokens) -> str:
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    r = requests.post(
        f"{base.rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "messages": msgs, "temperature": temperature, "max_tokens": max_tokens},
        timeout=300,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]
