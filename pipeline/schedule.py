"""Publishing slots: 2 long videos + 2 Shorts a week, from config/channel.yaml."""
from __future__ import annotations

import datetime as dt
import json

from . import config

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def _slots(kind: str, after: dt.datetime, weeks: int = 4) -> list[dt.datetime]:
    out = []
    base = after.date()
    for d in range(weeks * 7 + 1):
        day = base + dt.timedelta(days=d)
        for s in config.channel()["schedule"][kind]:
            if DAYS.index(s["weekday"]) == day.weekday():
                hh, mm = map(int, s["time"].split(":"))
                t = dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=dt.timezone.utc)
                if t > after:
                    out.append(t)
    return sorted(out)


def booked() -> set[str]:
    p = config.STATE_DIR / "schedule.json"
    return set(json.loads(p.read_text())) if p.exists() else set()


def book(t: dt.datetime) -> None:
    p = config.STATE_DIR / "schedule.json"
    b = booked() | {t.isoformat()}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(sorted(b), indent=1))


def next_free(kind: str, after: dt.datetime | None = None, min_lead_hours: int = 6) -> dt.datetime:
    after = (after or dt.datetime.now(dt.timezone.utc)) + dt.timedelta(hours=min_lead_hours)
    taken = booked()
    skip = set(map(str, config.channel()["schedule"].get("skip_dates", [])))
    for t in _slots(kind, after):
        if t.isoformat() not in taken and t.date().isoformat() not in skip:
            return t
    raise RuntimeError("no free slot in the next 4 weeks")


def short_slot_after(long_time: dt.datetime) -> dt.datetime:
    """The Short goes out at the first Shorts slot AFTER its long video is public (funnel)."""
    return next_free("shorts", after=long_time, min_lead_hours=12)
