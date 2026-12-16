"""Monthly metadata refresh, CTR-gated.

Only videos whose impressions CTR is below the threshold (default 6.5%), with enough impressions,
older than min_age_days and not changed within cooldown_days are touched. For each, the LLM
proposes a new title and the pipeline renders a new thumbnail from the episode's own frames.
Proposals go to a review issue; with refresh.auto_apply = true they're applied directly.
Every change is logged in state/changes.json (cooldown + before/after CTR tracking).
"""
from __future__ import annotations

import datetime as dt
import json

from . import config, llm, youtube

CHANGES = config.STATE_DIR / "changes.json"


def _changes() -> list[dict]:
    return json.loads(CHANGES.read_text()) if CHANGES.exists() else []


def views_rising(video_ids: list[str]) -> set[str]:
    """Owner rule N11: videos whose last-7-day views beat the previous 7 days are left alone."""
    today = dt.date.today()
    def window(a, b):
        res = youtube.analytics().reports().query(
            ids="channel==MINE", startDate=a.isoformat(), endDate=b.isoformat(), metrics="views",
            dimensions="video", filters="video==" + ",".join(video_ids)).execute()
        return {r[0]: r[1] for r in res.get("rows", [])}
    if not video_ids:
        return set()
    recent = window(today - dt.timedelta(days=7), today)
    before = window(today - dt.timedelta(days=14), today - dt.timedelta(days=8))
    ratio = config.channel()["refresh"]["rising_ratio"]
    return {v for v in video_ids if recent.get(v, 0) > ratio * before.get(v, 0) and recent.get(v, 0) > 0}


def candidates() -> list[dict]:
    cfg = config.channel()["refresh"]
    ctr = youtube.reach_ctr(28)
    recent = {c["video_id"]: c["date"] for c in _changes()}
    today = dt.date.today()
    api = youtube.yt()
    out = []
    # N11: never touch CTR >= threshold; never touch videos with rising views
    ids = [v for v, d in ctr.items() if d["impressions"] >= cfg["min_impressions"] and d["ctr"] < cfg["ctr_threshold"]]
    if cfg.get("skip_if_views_rising", True):
        rising = set()
        for i in range(0, len(ids), 50):
            rising |= views_rising(ids[i:i + 50])
        ids = [v for v in ids if v not in rising]
    for i in range(0, len(ids), 50):
        for item in api.videos().list(part="snippet,contentDetails", id=",".join(ids[i:i + 50])).execute()["items"]:
            vid = item["id"]
            published = dt.date.fromisoformat(item["snippet"]["publishedAt"][:10])
            if (today - published).days < cfg["min_age_days"]:
                continue
            if vid in recent and (today - dt.date.fromisoformat(recent[vid])).days < cfg["cooldown_days"]:
                continue
            if "PT" in item["contentDetails"]["duration"] and "M" not in item["contentDetails"]["duration"]:
                continue   # Shorts are not in scope
            out.append({"video_id": vid, "title": item["snippet"]["title"], "ctr": ctr[vid]["ctr"],
                        "impressions": ctr[vid]["impressions"], "description": item["snippet"]["description"]})
    out.sort(key=lambda c: c["ctr"])
    return out[: cfg["max_changes_per_run"]]


def propose(c: dict) -> dict:
    past = [x["old_title"] for x in _changes() if x["video_id"] == c["video_id"]]
    titles = llm.complete_json(
        f"This wildlife documentary's title has a {c['ctr']:.1%} click-through rate on {c['impressions']} impressions. "
        f"Current title: \"{c['title']}\". Previously tried: {past}. Description start: {c['description'][:600]}\n"
        "Write 3 new titles under 60 characters that are specific, honest to the video, create a curiosity gap, "
        "and differ in angle from the current one. Under 55 characters. Only promise what the current title/description "
        "already shows happens. No gore words. JSON list.")
    return {**c, "proposed_titles": titles}


def apply(video_id: str, old_title: str, new_title: str, old_ctr: float) -> None:
    # Re-check right before writing: the gate must hold at apply time, not just at proposal time.
    cur = youtube.reach_ctr(28).get(video_id, {"ctr": 0.0})
    if cur["ctr"] >= config.channel()["refresh"]["ctr_threshold"] or video_id in views_rising([video_id]):
        print(f"skip {video_id}: now a high performer (N11)")
        return
    youtube.update_metadata(video_id, title=new_title)
    log = _changes()
    log.append({"video_id": video_id, "date": dt.date.today().isoformat(), "old_title": old_title,
                "new_title": new_title, "ctr_before": round(old_ctr, 4)})
    CHANGES.write_text(json.dumps(log, indent=1))


def run() -> list[dict]:
    props = [propose(c) for c in candidates()]
    if config.channel()["refresh"]["auto_apply"]:
        for p in props:
            apply(p["video_id"], p["title"], p["proposed_titles"][0], p["ctr"])
    return props
