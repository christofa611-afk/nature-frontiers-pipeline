"""Sound library: ambient beds, music beds and SFX.

Lookup order for each sound name:
  1. assets/<kind>/<name>*.wav|mp3|ogg|flac   (your own files, e.g. YouTube Audio Library downloads)
  2. Freesound.org, filtered to CC0 only (free API key: FREESOUND_API_KEY), cached in assets/cache/
  3. a synthesised fallback (so a render never fails; the review issue lists every fallback used)
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import requests

from . import config

ASSETS = config.ROOT / "assets"
CACHE = ASSETS / "cache"

QUERIES = {
    "ambient": {
        "river": "river flowing water ambience", "savanna": "savanna ambience birds insects day",
        "forest": "forest ambience birds", "snow": "winter wind snow ambience", "reeds": "reeds wind marsh",
        "night": "african night insects ambience", "wind": "wind grass field", "ocean": "ocean waves ambience",
        "jungle": "tropical rainforest ambience", "silence": "room tone quiet outdoor",
    },
    "music": {
        "calm": "cinematic ambient pad calm", "tension": "cinematic tension drone dark",
        "pulse": "cinematic pulse suspense percussion", "resolve": "cinematic warm strings resolve",
        "silence": "",
    },
    "sfx": {
        "splash": "water splash", "ripple": "water ripple small", "reeds": "reeds rustle", "growl": "lion growl",
        "roar": "lion roar distant", "hiss": "snake hiss", "birds_takeoff": "birds flying away flock",
        "footsteps_mud": "footsteps mud animal", "thunder": "thunder distant rumble", "wind_gust": "wind gust",
        "heartbeat": "heartbeat slow", "insects_stop": "crickets", "whoosh": "whoosh cinematic transition",
        "low_hit": "cinematic boom hit low",
    },
}
SYNTH = {   # ffmpeg lavfi fallbacks
    "ambient": "anoisesrc=color=brown:amplitude=0.08,lowpass=f=900",
    "music": "sine=frequency=55,volume=0.25[a];sine=frequency=82.4,volume=0.15[b];[a][b]amix=2",
    "sfx": "anoisesrc=color=pink:amplitude=0.4:duration=0.6,afade=t=out:st=0.1:d=0.5",
}


def get(kind: str, name: str, min_seconds: float = 0) -> tuple[Path | None, str]:
    """Returns (path, licence-note). Path is None for deliberate silence."""
    if name == "silence" and kind == "music":
        return None, "silence"
    for ext in ("wav", "mp3", "ogg", "flac"):
        own = sorted((ASSETS / kind).glob(f"{name}*.{ext}"))
        if own:
            return own[0], "own/licensed (assets folder)"
    cached = CACHE / kind / f"{name}.wav"
    if cached.exists():
        return cached, "CC0 (Freesound, cached)"
    if not config.dry_run() and os.environ.get("FREESOUND_API_KEY"):
        p = _freesound(kind, name, min_seconds)
        if p:
            return p, "CC0 (Freesound)"
    return _synth(kind, name), "synthesised fallback"


def _freesound(kind: str, name: str, min_seconds: float) -> Path | None:
    q = QUERIES[kind].get(name, name.replace("_", " "))
    dur = "[30 TO 600]" if kind != "sfx" else "[0.2 TO 8]"
    r = requests.get("https://freesound.org/apiv2/search/text/", timeout=60, params={
        "query": q, "filter": f'license:"Creative Commons 0" duration:{dur}', "sort": "rating_desc",
        "fields": "id,name,previews,license,username,duration", "page_size": 10,
        "token": os.environ["FREESOUND_API_KEY"]})
    r.raise_for_status()
    for res in r.json().get("results", []):
        url = res["previews"].get("preview-hq-ogg") or res["previews"].get("preview-hq-mp3")
        if not url:
            continue
        dest = CACHE / kind / f"{name}.wav"
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".src")
        tmp.write_bytes(requests.get(url, timeout=120).content)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(tmp), "-ar", "48000", "-ac", "1", str(dest)],
                       check=True)
        tmp.unlink()
        (dest.with_suffix(".txt")).write_text(f"freesound #{res['id']} by {res['username']} - {res['license']}\n")
        return dest
    return None


def _synth(kind: str, name: str) -> Path:
    dest = CACHE / "synth" / f"{kind}_{name}.wav"
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    seconds = 1.0 if kind == "sfx" else 60
    graph = SYNTH[kind]
    if kind == "music":
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-t", str(seconds),
               "-i", "sine=frequency=55", "-f", "lavfi", "-t", str(seconds), "-i", "sine=frequency=82.4",
               "-filter_complex", "[0][1]amix=2,volume=0.3", "-ar", "48000", "-ac", "1", str(dest)]
    else:
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-t", str(seconds), "-i", graph,
               "-ar", "48000", "-ac", "1", str(dest)]
    subprocess.run(cmd, check=True)
    return dest
