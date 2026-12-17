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
    try:
        return _complete(provider, prompt, system, temperature, max_tokens, json_mode)
    except (LLMError, requests.HTTPError) as exc:
        if provider == "cloudflare" or not _cf_ready():
            raise
        # Free fallback when Gemini's free quota is used up: Llama 3.3 70B on Cloudflare Workers AI
        # (same CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN secrets; 10,000 free neurons a day).
        print(f"  LLM: {provider} unavailable ({type(exc).__name__}); using Cloudflare Workers AI", flush=True)
        return _complete("cloudflare", prompt, system, temperature, max_tokens, json_mode)


def _cf_ready() -> bool:
    return bool(os.environ.get("CLOUDFLARE_ACCOUNT_ID") and os.environ.get("CLOUDFLARE_API_TOKEN"))


def _complete(provider, prompt, system, temperature, max_tokens, json_mode) -> str:
    for attempt in range(6):
        try:
            if provider == "gemini":
                return _gemini_chain(prompt, system, temperature, max_tokens, json_mode)
            if provider == "groq":
                return _openai_compat(
                    "https://api.groq.com/openai/v1",
                    os.environ["GROQ_API_KEY"],
                    os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"),
                    prompt, system, temperature, max_tokens,
                )
            if provider == "cloudflare":
                return _openai_compat(
                    f"https://api.cloudflare.com/client/v4/accounts/{os.environ['CLOUDFLARE_ACCOUNT_ID'].strip()}/ai/v1",
                    os.environ["CLOUDFLARE_API_TOKEN"].strip(),
                    os.environ.get("CF_LLM_MODEL", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"),
                    prompt, system, temperature, min(max_tokens, 8000),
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


GEMINI_CHAIN = ["gemini-flash-latest", "gemini-2.5-flash", "gemini-flash-lite-latest", "gemini-2.5-flash-lite"]
_dead: set[str] = set()  # models whose free quota is used up (or unknown) for this run


_available: list[str] | None = None
_last_call = 0.0


def _discover() -> list[str]:
    """Text 'flash' models this key can use right now (names change; ask the API instead of guessing)."""
    global _available
    if _available is None:
        try:
            r = requests.get("https://generativelanguage.googleapis.com/v1beta/models",
                             params={"key": os.environ["GEMINI_API_KEY"], "pageSize": 200}, timeout=60)
            r.raise_for_status()
            names = [m["name"].split("/", 1)[1] for m in r.json().get("models", [])
                     if "generateContent" in m.get("supportedGenerationMethods", [])]
            bad = ("image", "tts", "audio", "live", "embedding", "vision", "thinking-exp", "learnlm", "gemma")
            _available = [n for n in names if "flash" in n and not any(b in n for b in bad)]
            print(f"  Gemini models available: {', '.join(_available[:12])}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"  could not list Gemini models ({type(exc).__name__}); using defaults", flush=True)
            _available = []
    return _available


def _pace():
    """Free tiers allow only a few requests per minute: space calls out instead of hammering 429s."""
    global _last_call
    gap = float(os.environ.get("GEMINI_MIN_INTERVAL", "20"))
    wait = _last_call + gap - time.time()
    if wait > 0:
        time.sleep(wait)
    _last_call = time.time()


def _gemini_chain(prompt, system, temperature, max_tokens, json_mode) -> str:
    """Each Gemini model has its own free quota: when one is exhausted, move to the next."""
    avail = _discover()
    preferred = [m.strip() for m in os.environ.get("GEMINI_MODELS", "").split(",") if m.strip()] or \
        ([os.environ["GEMINI_MODEL"]] if os.environ.get("GEMINI_MODEL") else []) + GEMINI_CHAIN
    if avail:  # keep preferred order, drop what the key can't use, then add the other flash models
        rest = sorted((m for m in avail if m not in preferred), key=lambda m: ("lite" in m, "preview" in m, m))
        models = [m for m in preferred if m in avail or m.endswith("-latest")] + rest
    else:
        models = preferred
    last = None
    for model in dict.fromkeys(models):
        if model in _dead:
            continue
        for attempt in range(3):
            try:
                _pace()
                return _gemini(prompt, system, temperature, max_tokens, json_mode, model)
            except requests.HTTPError as exc:
                code = exc.response.status_code if exc.response is not None else 0
                if code != 404 or last is None:
                    last = exc
                code = exc.response.status_code if exc.response is not None else 0
                body = exc.response.text[:400] if exc.response is not None else ""
                if code == 429:
                    print(f"  {model}: 429 {' '.join(body.split())[:220]}", flush=True)
                if code == 404 or (code == 429 and ("PerDay" in body or "per day" in body.lower())):
                    print(f"  {model}: {'not available' if code == 404 else 'daily free quota used'}; next model",
                          flush=True)
                    _dead.add(model)
                    break
                if code in (429, 500, 502, 503, 504):
                    time.sleep(min(60, 15 * 2 ** attempt))
                    continue
                raise
        else:
            print(f"  {model}: still rate limited; trying next model", flush=True)
    if last is not None:
        raise last
    raise LLMError("no Gemini model available")


def _gemini(prompt, system, temperature, max_tokens, json_mode=False, model=None) -> str:
    model = model or os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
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
