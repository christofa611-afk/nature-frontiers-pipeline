"""Owner production standard (Dec 17 2026): titles >= 98/100, thumbnails >= 98/100, description and tags 100/100,
script engineered for >= 60% average view percentage. Every item is scored by an AI judge against a fixed rubric
and rewritten until it reaches the bar (max a few rounds); anything still below the bar is flagged in the review.

These are INTERNAL rubric scores that steer quality. They are not YouTube numbers and do not guarantee CTR or
retention; real CTR/APV are tracked by the weekly KPI report.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

import requests

from . import config, llm

STYLE = ("Nature Frontiers house style (from the channel's own videos): cold open at the climax, one animal family "
         "story, short punchy lines, rule-of-3 science tells, a false resolution, a near-miss climax with no gore, a "
         "moral line, and a cliffhanger tease of the next episode.")

TITLE_RUBRIC = """Score each YouTube title 0-100 for a wildlife documentary channel. 25 curiosity gap that the video
truly pays off (no misleading clickbait), 20 clear subject (species named or instantly implied), 15 emotional
stakes, 15 searchable phrasing a viewer would type, 10 under 55 characters and front-loaded, 10 fits the series
and the thumbnail, 5 no ALL CAPS spam/emoji spam. Penalise anything the script does not deliver."""

DESC_RUBRIC = """Score this YouTube description + tags 0-100. 20 first 2 lines hook + main search terms naturally,
15 accurate chapter timestamps, 15 honest AI-generated-content disclosure, 15 natural prose (no keyword stuffing),
10 links to the series playlist / next episode, 10 max 3 relevant hashtags, 10 tags: 10-15 specific, relevant,
no misleading or competitor/celebrity names, 5 correct spelling and no policy-risk words."""

THUMB_RUBRIC = """You are a YouTube thumbnail expert. Score this thumbnail 0-100 for the given title: 25 instant
readability at phone size, 20 one clear focal subject with sharp eyes, 15 emotion/tension, 15 contrast and colour
separation, 10 text 0-2 words and legible (or no text), 10 photoreal (no cartoon/CGI look, no deformed anatomy),
5 matches the title without repeating it. Penalise clutter, gore, misleading content."""


def _judge(rubric: str, payload: dict) -> list[dict] | dict:
    return llm.complete_json(
        rubric + "\n\nReturn JSON. For a list input return a list of {\"item\", \"score\", \"fix\"}; for a single "
        "item return {\"score\", \"fix\"}.\n\nINPUT:\n" + json.dumps(payload, ensure_ascii=False),
        system="Strict, calibrated YouTube packaging reviewer. A 98+ is rare and earned.", temperature=0.1)


def best_titles(script: dict, need: int = 3, bar: int | None = None, rounds: int = 3) -> tuple[list[str], list[dict]]:
    bar = bar or config.channel().get("quality_bar", {}).get("title", 98)
    pool = {t: None for t in script.get("titles", [])}
    scored: list[dict] = []
    ctx = {"series": script.get("series_title"), "species": script.get("species"),
           "synopsis": " ".join(c.get("summary", "") for c in script.get("chapters", []))[:1500]}
    for r in range(rounds):
        todo = [t for t, v in pool.items() if v is None]
        if todo:
            res = _judge(TITLE_RUBRIC, {"context": ctx, "titles": todo})
            for x in res if isinstance(res, list) else []:
                if x.get("item") in pool:
                    pool[x["item"]] = x
        scored = sorted((v for v in pool.values() if v), key=lambda v: -float(v.get("score", 0)))
        good = [v for v in scored if float(v.get("score", 0)) >= bar and len(v["item"]) <= 55]
        if len(good) >= need:
            return [v["item"] for v in good[:need]], scored
        fixes = "; ".join(v.get("fix", "") for v in scored[:3])
        new = llm.complete_json(
            f"Write 8 new YouTube titles (each under 55 characters) for this episode. {STYLE}\nContext: "
            f"{json.dumps(ctx)}\nBest so far: {[v['item'] for v in scored[:3]]}\nReviewer notes: {fixes}\n"
            "Return a JSON list of strings.", temperature=0.9)
        for t in new if isinstance(new, list) else []:
            if isinstance(t, str) and t.strip() and t not in pool:
                pool[t.strip()] = None
    return [v["item"] for v in scored[:need]], scored


def polish_description(desc: str, tags: list[str], script: dict, bar: int | None = None,
                       rounds: int = 3) -> tuple[str, list[str], dict]:
    from . import quality, seo
    bar = bar or config.channel().get("quality_bar", {}).get("description", 100)
    last: dict = {}
    for r in range(rounds):
        hard = quality.check_description(desc, seo.search_terms(script))
        last = _judge(DESC_RUBRIC, {"description": desc, "tags": tags})
        last = last if isinstance(last, dict) else {"score": 0}
        if not hard and float(last.get("score", 0)) >= bar:
            break
        fixed = llm.complete_json(
            "Revise this YouTube description and tags to fix every issue. Keep the AI disclosure line, the chapter "
            "timestamps and links exactly. Natural prose, no keyword lists, max 3 hashtags, 10-15 tags.\n"
            f"Issues: {hard + [last.get('fix', '')]}\nDESCRIPTION:\n{desc}\nTAGS: {tags}\n"
            "Return JSON {\"description\": str, \"tags\": [str]}.", temperature=0.3)
        if isinstance(fixed, dict) and fixed.get("description"):
            desc, tags = fixed["description"][:4900], [t for t in fixed.get("tags", tags) if isinstance(t, str)][:15]
    last["rule_errors"] = quality.check_description(desc, seo.search_terms(script))
    return desc, tags, last


def score_thumbnail(path: Path, title: str) -> dict:
    """Gemini looks at the actual image (free tier). Returns {"score", "fix"}; score -1 if no vision model answered."""
    key = os.environ.get("GEMINI_API_KEY")
    if not key or config.dry_run():
        return {"score": -1, "fix": "not scored (no vision model)"}
    body = {"contents": [{"role": "user", "parts": [
        {"text": THUMB_RUBRIC + f"\nTitle: {title}\nReturn JSON {{\"score\": int, \"fix\": str}}."},
        {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(path.read_bytes()).decode()}}]}],
        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"}}
    for model in ("gemini-flash-latest", "gemini-2.0-flash"):
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              params={"key": key}, json=body, timeout=120)
            r.raise_for_status()
            return llm.parse_json(r.json()["candidates"][0]["content"]["parts"][0]["text"])
        except Exception:  # noqa: BLE001
            continue
    return {"score": -1, "fix": "not scored (vision model unavailable)"}


RETENTION_RUBRIC = """You are a YouTube retention analyst for long-form wildlife documentaries. Read the script
beat by beat (with seconds) and predict the audience retention curve. Flag every beat where viewers are likely
to leave (slow setup, repeated info, no open question, payoff given too early, no visual change). Return JSON
{"predicted_avd_percent": int, "weak_beats": [{"id", "why", "fix"}]}."""


def retention_audit(script: dict) -> dict:
    from .script import iter_beats
    beats = [{"id": b.get("id"), "t": b.get("start"), "text": b["narration"]} for _, _, b in iter_beats(script)]
    res = llm.complete_json(RETENTION_RUBRIC + "\n\nSCRIPT:\n" + json.dumps(beats, ensure_ascii=False)[:60000],
                            temperature=0.1)
    return res if isinstance(res, dict) else {"predicted_avd_percent": 0, "weak_beats": []}


def engineer_retention(script: dict, bar: int | None = None, rounds: int = 2) -> dict:
    """Rewrites weak beats (narration only, same facts, same length) until the predicted AVD reaches the bar."""
    from .script import iter_beats
    bar = bar or config.channel().get("quality_bar", {}).get("retention_percent", 60)
    audit = retention_audit(script)
    for r in range(rounds):
        if float(audit.get("predicted_avd_percent", 0)) >= bar or not audit.get("weak_beats"):
            break
        weak = {w.get("id"): w for w in audit["weak_beats"][:12] if isinstance(w, dict)}
        by_id = {b.get("id"): b for _, _, b in iter_beats(script)}
        todo = [{"id": i, "text": by_id[i]["narration"], "fix": w.get("fix", "")} for i, w in weak.items() if i in by_id]
        if not todo:
            break
        new = llm.complete_json(
            f"Rewrite each beat's narration to fix the retention problem. {STYLE} Keep every fact true, keep the "
            "same length (+-10% words), no new claims, no gore. Return JSON list [{\"id\", \"text\"}].\n"
            + json.dumps(todo, ensure_ascii=False), temperature=0.6)
        for x in new if isinstance(new, list) else []:
            if isinstance(x, dict) and x.get("id") in by_id and x.get("text"):
                by_id[x["id"]]["narration"] = x["text"].strip()
                script.setdefault("_changed_beats", []).append(x["id"])
        audit = retention_audit(script)
    script["retention_audit"] = {"predicted_avd_percent": audit.get("predicted_avd_percent"),
                                 "bar": bar, "weak_beats": audit.get("weak_beats", [])[:5]}
    return script
