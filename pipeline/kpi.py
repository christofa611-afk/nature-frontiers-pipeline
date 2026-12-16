"""Weekly KPI report: targets with tracking, not promises.

Writes docs/KPI.md with long-form watch hours (the only hours that count for YPP), average %
viewed per video against the 75% target, CTR against 10%, and the projection to 4,000 / 8,000
hours at the current 28-day pace.
"""
from __future__ import annotations

import datetime as dt

from . import config, youtube


def report(start: dt.date | None = None) -> str:
    t = config.channel()["targets"]
    today = dt.date.today()
    start = start or today - dt.timedelta(days=365)
    total_h = youtube.channel_watch_hours(start, today)
    last28_h = youtube.channel_watch_hours(today - dt.timedelta(days=28), today)
    pace_per_day = last28_h / 28
    rows = youtube.video_stats(today - dt.timedelta(days=28), today)
    try:
        ctr = youtube.reach_ctr(28)
    except Exception:
        ctr = {}

    def eta(goal):
        left = goal - total_h
        if left <= 0:
            return "reached"
        return f"~{left / pace_per_day:.0f} days at current pace" if pace_per_day > 0 else "no current pace"

    lines = [
        f"# KPI report - {today.isoformat()}", "",
        "Targets are targets. Nothing in this pipeline can guarantee clicks, retention or watch hours.", "",
        "| Metric | Now | Target |", "|---|---|---|",
        f"| Long-form watch hours (last 365 days) | {total_h:,.0f} | {t['watch_hours_goal']:,} (YPP) / {t['stretch_watch_hours']:,} |",
        f"| Long-form watch hours, last 28 days | {last28_h:,.0f} | {t['stretch_watch_hours'] / (sum(t['months']) / 2 * 30) * 28:,.0f} needed per 28 days for the stretch goal |",
        f"| ETA to {t['watch_hours_goal']:,} h | {eta(t['watch_hours_goal'])} | |",
        f"| ETA to {t['stretch_watch_hours']:,} h | {eta(t['stretch_watch_hours'])} | |",
        "", "## Per video (last 28 days, long-form)", "",
        "| Video | Views | Watch h | Avg % viewed | CTR | Flags |", "|---|---|---|---|---|---|",
    ]
    for r in rows[:40]:
        vid = r["video"]
        c = ctr.get(vid, {}).get("ctr")
        flags = []
        if r["averageViewPercentage"] < 40:
            flags.append("retention: check the first 60 s in Studio")
        if c is not None and c < config.channel()["refresh"]["ctr_threshold"]:
            flags.append("refresh candidate")
        lines.append(f"| [{vid}](https://youtu.be/{vid}) | {r['views']:,} | {r['estimatedMinutesWatched'] / 60:,.1f} | "
                     f"{r['averageViewPercentage']:.0f}% (target {t['avg_percentage_viewed']:.0%}) | "
                     f"{'' if c is None else f'{c:.1%}'} | {', '.join(flags)} |")
    return "\n".join(lines) + "\n"
