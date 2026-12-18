"""Reviewer-grade visual check (owner rule: no flawed or irrelevant scene, ultra-realistic animals).

An AI vision model looks at the actual frames like a documentary editor and rejects: wrong or merged anatomy,
extra/missing limbs or heads, animals fused together, oversaturated or "CGI/plastic" look, cartoon style, a subject
that does not match the scene's narration, text/watermarks. Gemini (free tier) first, Cloudflare Workers AI vision
as fallback. Fail-closed: if no reviewer answers, the clip is not used.
"""
from __future__ import annotations

import base64
import io
import json
import os
import time

import requests

from . import config, llm

RUBRIC = """You are a strict wildlife-documentary picture editor. These frames are from ONE shot that must look like
real camera footage from a top nature documentary. Scene description: "{scene}". Animals that must be visible: {species}.
Judge strictly. Return JSON:
{{"realism": 0-100 (100 = indistinguishable from real footage; deduct for CGI/plastic/glossy look, oversaturated
or orange colour cast, painterly or cartoon style, smeared textures),
 "anatomy_ok": true/false (false for any extra/missing/merged head, limb, tail, eye, jaw, animals fused together,
   impossible pose, wrong species features such as a mane on a lioness),
 "matches_scene": true/false (the described animal and action are clearly what we see),
 "issues": "short list"}}"""

MIN_REALISM = int(os.environ.get("NF_VISION_MIN", "88"))


def _jpeg_b64(img) -> str:
    buf = io.BytesIO()
    img.convert("RGB").resize((768, int(768 * img.height / img.width))).save(buf, "JPEG", quality=88)
    return base64.b64encode(buf.getvalue()).decode()


def _gemini(prompt: str, images) -> dict:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("no GEMINI_API_KEY")
    parts = [{"text": prompt}] + [{"inline_data": {"mime_type": "image/jpeg", "data": _jpeg_b64(i)}} for i in images]
    last = None
    for model in llm._gemini_chain_models() if hasattr(llm, "_gemini_chain_models") else llm.GEMINI_CHAIN:
        if model in llm._dead:
            continue
        try:
            for wait in (0, 30, 60):   # free tier: per-minute limits, so wait and retry the same model
                time.sleep(wait)
                llm._pace()
                r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                  params={"key": key}, timeout=120, json={
                                      "contents": [{"role": "user", "parts": parts}],
                                      "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"}})
                if r.status_code != 429:
                    break
            if r.status_code in (404, 429):
                last = f"{model}: {r.status_code}"
                continue
            r.raise_for_status()
            return llm.parse_json(r.json()["candidates"][0]["content"]["parts"][0]["text"])
        except Exception as exc:  # noqa: BLE001
            last = f"{model}: {exc}"
    raise RuntimeError(f"Gemini vision unavailable ({last})")


def _cloudflare(prompt: str, images) -> dict:
    acct, tok = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip(), os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if not (acct and tok):
        raise RuntimeError("no Cloudflare credentials")
    content = [{"type": "text", "text": prompt}] + [
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_jpeg_b64(i)}"}} for i in images[:1]]
    r = requests.post(f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/v1/chat/completions", timeout=120,
                      headers={"Authorization": f"Bearer {tok}"},
                      json={"model": os.environ.get("CF_VISION_MODEL", "@cf/mistralai/mistral-small-3.1-24b-instruct"), "temperature": 0,
                            "messages": [{"role": "user", "content": content}]})
    r.raise_for_status()
    return llm.parse_json(r.json()["choices"][0]["message"]["content"])


def review(images, shot: dict) -> dict:
    """Returns {"pass", "realism", "anatomy_ok", "matches_scene", "issues", "by"}."""
    if config.dry_run():
        return {"pass": True, "by": "dry-run"}
    scene = shot.get("prompt", "").split(". Setting:")[0][:400]
    named = [sp for sp in shot.get("species", []) if sp.lower() in shot.get("prompt", "").lower()] or "the scene's animal"
    prompt = RUBRIC.format(scene=scene, species=json.dumps(named))
    for name, fn in (("gemini", _gemini), ("cloudflare", _cloudflare)):
        try:
            v = fn(prompt, images)
            ok = (float(v.get("realism", 0)) >= MIN_REALISM and v.get("anatomy_ok") is True
                  and v.get("matches_scene") is True)
            return {"pass": ok, "realism": v.get("realism"), "anatomy_ok": v.get("anatomy_ok"),
                    "matches_scene": v.get("matches_scene"), "issues": str(v.get("issues", ""))[:200], "by": name}
        except Exception as exc:  # noqa: BLE001
            print(f"  vision review via {name} failed: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
    return {"pass": False, "issues": "no reviewer available (fail-closed)", "by": None}
