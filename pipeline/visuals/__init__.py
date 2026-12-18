"""Shot planning and visual sourcing.

Every narration beat becomes one or more shots. Cut length follows the pacing rules in
config/channel.yaml (3-5 s in the first minute, 5-9 s later, faster during countdowns).

Source priority per shot:
  hero shots (cold open, Shorts window, climax)  -> AI video clip (Wan 2.1 / LTX on a free GPU)
  other story shots                              -> AI still + slow camera move (FLUX.1-schnell)
  establishing / habitat shots                   -> CC0 / public-domain stock if found, else AI still
  diagram shots                                  -> rendered locally (Pillow) on top of an aerial still
Every asset is written to licenses.json with its source and licence for the review issue.
"""
from __future__ import annotations

import json
import os
import random
from pathlib import Path

from .. import config

LOOK = ("photorealistic wildlife documentary footage, telephoto lens, natural light, shallow depth "
        "of field, realistic animal anatomy and fur/scale texture, natural muted colours, soft natural light, "
        "natural real-time speed of movement, "
        "no text, no watermark, no blood, no injury")
# Photoreal only (owner rule Dec 17 2026): every stylized look is negated.
NEGATIVE = ("blood, gore, wound, injury, dead animal, cartoon, anime, manga, illustration, drawing, sketch, "
            "painting, watercolor, 3d render, CGI, CG, video game, unreal engine, clay, toy, plastic, "
            "stylized, cel shading, comic, pixar, disney, low quality, blurry, oversaturated, "
            "slow motion, timelapse, fast forward, sped up, jerky motion, frozen, static, "
            "text, subtitles, watermark, logo, extra limbs, deformed, distorted anatomy, morphing, humans")


def _shot_lengths(total: float, start: float, cfg: dict, tense: bool) -> list[float]:
    """Split a beat into cuts of lo-hi seconds (never above max_shot_seconds), with natural jitter."""
    import math
    lo, hi = cfg["first_minute_cut_every_seconds"] if start < 60 or tense else cfg["later_cut_every_seconds"]
    mx = min(hi, cfg.get("max_shot_seconds", 6))
    n = max(1, math.ceil(total / mx), round(total / ((lo + hi) / 2)))
    weights = [random.uniform(0.85, 1.15) for _ in range(n)]
    out = [total * w / sum(weights) for w in weights]
    while max(out) > mx:            # jitter pushed one over the cap: even split instead
        n += 1 if total / n > mx else 0
        out = [total / n] * n
    return [round(d, 2) for d in out]


import re as _re

_FRAMING = _re.compile(r"\b(close-up|close up|macro|wide|aerial|drone|medium|low[- ]angle|overhead|tracking)\b", _re.I)
_SPEED = _re.compile(r"\b(slow[- ]?motion|slow-mo|time[- ]?lapse|sped[- ]up|fast[- ]forward|in slow motion)\b,?\s*", _re.I)


def _clean_visual(text: str) -> str:
    """Owner rule: natural real-time pace, so speed effects are removed from scene descriptions."""
    out = _SPEED.sub("", text).strip()
    return out[0].upper() + out[1:] if out else out


SPECIES_LOOK = {   # anatomy cues that image models often get wrong
    "lioness": "adult female African lion (lioness) with NO mane, sleek short fur",
    "nile crocodile": "one Nile crocodile with a single head, natural olive-grey scales, realistic eyes",
    "crocodile": "one crocodile with a single head, natural olive-grey scales, realistic eyes",
}


def _cast(visual: str, outline: dict) -> str:
    """Only the characters this scene actually shows (listing everyone adds extra animals to the frame)."""
    v = visual.lower()
    def hit(c):
        name = _re.sub(r"^(the|a|an)\s+", "", str(c.get("name_or_role", "")).lower()).strip()
        sp = str(c.get("species", "")).lower().strip()
        return any(x and _re.search(rf"\b{_re.escape(x)}\b", v) for x in (name, name.rstrip("s"), sp))
    keep = [c for c in outline.get("characters", []) if hit(c)]
    bits = [f"{c.get('name_or_role')}: {c.get('species')}, {c.get('age_or_size')}, {c.get('distinctive_look')}"
            for c in keep]
    for k in sorted(SPECIES_LOOK, key=len, reverse=True):   # most specific match only
        if k in v:
            bits.append(SPECIES_LOOK[k])
            v = v.replace(k, "")
    n = "Only the animals described, no extra animals. "
    return (("Characters: " + "; ".join(bits) + ". ") if bits else "") + n


def plan_shots(script: dict, seed: int | None = None) -> list[dict]:
    from ..script import iter_beats

    random.seed(seed if seed is not None else hash(script["episode_id"]) & 0xFFFF)
    cfg = config.channel()["long_form"]
    outline = script.get("outline", {})
    chars = "; ".join(
        f"{c.get('name_or_role')}: {c.get('species')}, {c.get('age_or_size')}, {c.get('distinctive_look')}"
        for c in outline.get("characters", []))
    setting = outline.get("setting", {})
    place = f"{setting.get('place', '')}, {setting.get('season', '')}, {setting.get('time_of_day', '')}"
    shots = []
    for _, ch, b in iter_beats(script):
        tense = b.get("music") in ("tension", "pulse") or b.get("climax")
        hero = ch.get("cold_open") or b.get("climax") or b.get("short_candidate")
        lengths = _shot_lengths(b["dur"], b["start"], cfg, tense)
        t = b["start"]
        for k, d in enumerate(lengths):
            angle = b.get("shot", "medium") if k == 0 else random.choice(
                ["close", "medium", "wide", "macro", "low angle", "over-the-shoulder"])
            kind = "diagram" if b.get("shot") == "diagram" and k == 0 else ("video" if hero else "image")
            if kind == "image" and b.get("shot") in ("wide", "aerial") and k == 0:
                kind = "stock_or_image"
            if config.channel()["policy"].get("video_only"):
                kind = "video"
            visual = _clean_visual(b["visual"])
            has_framing = bool(_FRAMING.search(visual))
            if k == 0:
                lead = "" if has_framing else f"{angle} shot. "
            else:   # a different camera angle of the same moment: drop the first cut's framing words
                visual = _re.sub(r"\s{2,}", " ", _re.sub(r"\b(shot|view)\s+of\b", "", _FRAMING.sub("", visual),
                                                          count=1, flags=_re.I)).strip(" ,.")
                lead = f"{angle} shot, a different camera angle of the same moment: "
            shots.append({
                "id": f"{b['id']}_{k}", "beat": b["id"], "start": round(t, 2), "dur": round(d, 2),
                "kind": kind, "angle": angle, "sfx": b.get("sfx", []) if k == 0 else [],
                "prompt": f"{lead}{visual}. Setting: {place}. {_cast(visual, outline)}{LOOK}",
                "negative": NEGATIVE, "species": script.get("species", []),
                "move": random.choice(["push_in", "pull_out", "pan_left", "pan_right", "tilt_up"]),
            })
            t += d
    tease = script["end_tease"]
    shots.append({"id": "tease_0", "beat": "tease", "start": tease["start"],
                  "dur": round(script["runtime_seconds"] - tease["start"], 2),
                  "kind": "video" if config.channel()["policy"].get("video_only") else "image", "angle": "wide",
                  "sfx": [], "move": "pull_out", "negative": NEGATIVE, "species": script.get("species", []),
                  "prompt": f"wide establishing shot, {place}, golden hour, the {script['species'][0]} in the distance. {LOOK}"})
    return shots


def source_all(script: dict, shots: list[dict], outdir: Path, max_video: int | None = None) -> tuple[list[dict], list[dict]]:
    """Fills shot['file'] for every shot. Returns (shots, licences)."""
    from . import placeholder, stock

    outdir.mkdir(parents=True, exist_ok=True)
    licenses: list[dict] = []
    if config.dry_run():
        for s in shots:
            s["file"] = str(placeholder.make(s, outdir))
            licenses.append({"file": Path(s["file"]).name, "source": "placeholder", "license": "own"})
        return shots, licenses

    # 1) Stock for establishing shots (CC0/PD only unless config allows more)
    for s in shots:
        if s["kind"] == "stock_or_image":
            hit = stock.find(s, outdir)
            if hit:
                s["file"], s["kind"] = hit["file"], "stock"
                licenses.append(hit)
            else:
                s["kind"] = "image"

    # 2) Diagram base images are AI stills, labels added at render time
    for s in shots:
        if s["kind"] == "diagram":
            s["kind"], s["diagram"] = "image", True

    # 3) AI images + videos on the configured GPU worker
    for s in shots:  # resume: reuse GPU outputs restored from a checkpoint
        if s["kind"] in ("image", "video") and not s.get("file"):
            for ext in (".mp4", ".png", ".jpg"):
                f = outdir / f"{s['id']}{ext}"
                if f.exists():
                    s["file"], s["model"] = str(f), "open-weight"
                    if ext != ".mp4":
                        s["kind"] = "image"
                    s["resumed"] = True
                    break
    pending = [s for s in shots if s["kind"] in ("image", "video") and not s.get("resumed")]
    provider_img = os.environ.get("NF_IMAGES") or config.channel()["providers"]["images"]
    provider_vid = os.environ.get("NF_VIDEO") or config.channel()["providers"]["video"]
    if provider_vid == "none":
        for s in pending:
            if s["kind"] == "video":
                s["kind"] = "image"
    from . import zerogpu
    # Thumbnail sources are AI stills (thumbnails are images by nature; never used as footage)
    if zerogpu.cf_available():
        for s in pending:
            if s.get("beat") == "thumb" and not s.get("file"):
                try:
                    s["file"] = str(zerogpu.still(s["prompt"], 7 + len(s["id"]), outdir / f"{s['id']}.jpg",
                                                tier="phoenix"))
                    s["model"] = "FLUX.1-schnell (Cloudflare Workers AI)"
                    licenses.append({"file": Path(s["file"]).name, "source": f"AI ({s['model']})",
                                     "license": "generated", "prompt": s["prompt"][:300]})
                except Exception as exc:  # noqa: BLE001
                    print(f"  thumbnail still {s['id']} failed: {exc}", flush=True)
        pending = [s for s in pending if not s.get("file")]
    if pending and zerogpu.available():
        try:
            zerogpu.generate(pending, outdir)   # free daily clips first; the GPU worker fills the rest
        except Exception as exc:  # noqa: BLE001
            print(f"  ZeroGPU step skipped: {type(exc).__name__}: {exc}", flush=True)
        done = [s for s in pending if s.get("file")]
        for s in done:
            licenses.append({"file": Path(s["file"]).name, "source": f"AI ({s['model']})", "license": "generated",
                             "prompt": s["prompt"][:300]})
        pending = [s for s in pending if not s.get("file")]
    if pending and "kaggle" in (provider_img, provider_vid):
        from . import kaggle
        kaggle.generate(pending, outdir, max_video)
    elif pending and "comfyui" in (provider_img, provider_vid):
        from . import comfyui
        comfyui.generate(pending, outdir)
    for s in pending + [s for s in shots if s.get("resumed")]:
        if not s.get("file") or not Path(s["file"]).exists():
            # Never ship a hole: fall back to stock, then a placeholder that the gate will flag.
            hit = stock.find(s, outdir)
            if hit:
                s["file"] = hit["file"]
                licenses.append(hit)
            else:
                s["file"], s["missing"] = str(placeholder.make(s, outdir)), True
        else:
            licenses.append({"file": Path(s["file"]).name, "source": f"AI ({s.get('model', 'open-weight')})",
                             "license": "generated", "prompt": s["prompt"][:300]})
    (outdir / "licenses.json").write_text(json.dumps(licenses, indent=1))
    return shots, licenses
