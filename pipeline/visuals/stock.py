"""Stock sourcing with a strict licence filter.

Default: Wikimedia Commons, filtered to CC0 and public-domain files only (e.g. US Fish & Wildlife
Service and NPS photos). Optional: Pexels (free licence, not CC0; enable with PEXELS_API_KEY and
providers.stock including "pexels").

Never add sources that host other creators' documentary footage. YouTube's reused-content rules
treat that as reuse even when the clip is "free".
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import requests

from .. import config

UA = {"User-Agent": "NatureFrontiersPipeline/1.0 (wildlife documentary stock lookup)"}
OK_LICENSES = re.compile(r"^(cc0|public domain|pd\b|pd-|no restrictions)", re.I)


def find(shot: dict, outdir: Path) -> dict | None:
    providers = config.channel()["providers"]["stock"]
    query = " ".join(shot.get("species", [])[:1]) or "wildlife"
    if "wikimedia" in providers:
        hit = _wikimedia(query, shot, outdir)
        if hit:
            return hit
    if "pexels" in providers and os.environ.get("PEXELS_API_KEY"):
        return _pexels(query, shot, outdir)
    return None


_used: set[str] = set()


def _wikimedia(query: str, shot: dict, outdir: Path) -> dict | None:
    r = requests.get("https://commons.wikimedia.org/w/api.php", headers=UA, timeout=60, params={
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
        "gsrsearch": f"{query} filetype:bitmap", "gsrlimit": 30, "prop": "imageinfo",
        "iiprop": "url|extmetadata|size", "iiurlwidth": 1920})
    r.raise_for_status()
    pages = (r.json().get("query") or {}).get("pages", {})
    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        lic = meta.get("LicenseShortName", {}).get("value", "")
        if not OK_LICENSES.search(lic) or info.get("width", 0) < 1600 or page["title"] in _used:
            continue
        _used.add(page["title"])
        url = info.get("thumburl") or info["url"]
        path = outdir / f"{shot['id']}_stock.jpg"
        path.write_bytes(requests.get(url, headers=UA, timeout=120).content)
        return {"file": str(path), "source": info.get("descriptionurl"), "license": "PD" if "public" in lic.lower() else "CC0",
                "title": page["title"]}
    return None


def _pexels(query: str, shot: dict, outdir: Path) -> dict | None:
    r = requests.get("https://api.pexels.com/videos/search", timeout=60,
                     headers={"Authorization": os.environ["PEXELS_API_KEY"]},
                     params={"query": query, "orientation": "landscape", "size": "large", "per_page": 15})
    r.raise_for_status()
    for v in r.json().get("videos", []):
        if str(v["id"]) in _used:
            continue
        files = sorted([f for f in v["video_files"] if (f.get("width") or 0) >= 1920], key=lambda f: f["width"])
        if not files:
            continue
        _used.add(str(v["id"]))
        path = outdir / f"{shot['id']}_pexels.mp4"
        path.write_bytes(requests.get(files[0]["link"], timeout=300).content)
        return {"file": str(path), "source": v["url"], "license": "Pexels", "attribution": v["user"]["name"]}
    return None
