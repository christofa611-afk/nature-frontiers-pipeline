"""Chooses the next episode from the backlog, balancing regions and series."""
from __future__ import annotations

import datetime as dt
import json
import re
from collections import Counter

from . import config


def produced_episodes() -> list[dict]:
    out = []
    for p in sorted((config.STATE_DIR / "episodes").glob("*/script.json")):
        try:
            out.append(json.loads(p.read_text()))
        except json.JSONDecodeError:
            continue
    return out


def slugify(text: str, n: int = 6) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return "-".join(words[:n])


REGION_TARGET = {"africa": 0.5, "asia": 0.25, "europe": 0.125, "global": 0.125}


def next_episode(today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    series_by_id = {s["id"]: s for s in config.series()["series"]}
    done = produced_episodes()
    done_ideas = {e.get("idea") for e in done}
    recent_regions = Counter(series_by_id[e["series"]]["region"] for e in done[-8:] if e.get("series") in series_by_id)
    total = sum(recent_regions.values()) or 1

    def deficit(item):
        region = series_by_id[item["series"]]["region"]
        # Pillars only: balance across the active series instead of across world regions.
        n_recent = sum(1 for e in done[-6:] if e.get("series") == item["series"])
        return -n_recent

    active = {sid for sid, s in series_by_id.items() if s.get("active", s.get("existing", False))}
    candidates = [b for b in config.series()["backlog"]
                  if b["idea"] not in done_ideas and b["series"] in active]
    if not candidates:
        raise SystemExit("Backlog is empty: add ideas to config/series.yaml")
    # Highest regional deficit first; stable on backlog order otherwise.
    pick = max(enumerate(candidates), key=lambda ib: (round(deficit(ib[1]), 3), -ib[0]))[1]
    s = series_by_id[pick["series"]]
    episode_number = 1 + sum(1 for e in done if e.get("series") == pick["series"])
    previous = [e for e in done if e.get("series") == pick["series"]]
    return {
        "episode_id": f"{today.isoformat()}-{slugify(pick['idea'])}",
        "series": pick["series"],
        "series_title": s["playlist_title"],
        "episode_number": episode_number + int(s.get("published_episodes", 0)),
        "region": s["region"],
        "idea": pick["idea"],
        "species": pick["species"],
        "previous_cliffhanger": previous[-1]["end_tease"]["narration"] if previous else None,
    }
