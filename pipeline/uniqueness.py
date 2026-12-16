"""Uniqueness gates (owner rule: every video, thumbnail and title must be unique, never generic).

Fingerprints of everything published are stored in state/fingerprints.json and every new
episode is compared against ALL of them before it can reach review:
  thumbnails   perceptual hash (dHash 16x16) - must differ from every past thumbnail AND from
               the other two variants of the same episode
  video        sampled-frame dHashes - a new episode may not share more than 10% of its frames
               (near-duplicates) with any earlier episode, and may not reuse the same AI shot
               more than once inside itself
  titles       normalised word-trigram Jaccard - must stay below 0.5 against every past title
  script       handled by quality.originality (trigram cosine)
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from PIL import Image

from . import config

FP_FILE = config.STATE_DIR / "fingerprints.json"
THUMB_MIN_BITS = 40      # of 256 bits; lower = too similar
FRAME_MIN_BITS = 30
MAX_SHARED_FRAMES = 0.10
TITLE_MAX_JACCARD = 0.5


def dhash(img: Image.Image, size: int = 16) -> int:
    g = img.convert("L").resize((size + 1, size), Image.LANCZOS)
    px = list(g.getdata())
    bits = 0
    for row in range(size):
        for col in range(size):
            left = px[row * (size + 1) + col]
            right = px[row * (size + 1) + col + 1]
            bits = (bits << 1) | (left > right)
    return bits


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def load() -> dict:
    if FP_FILE.exists():
        return json.loads(FP_FILE.read_text())
    return {"thumbnails": {}, "frames": {}, "titles": {}}


def save(fp: dict) -> None:
    FP_FILE.parent.mkdir(parents=True, exist_ok=True)
    FP_FILE.write_text(json.dumps(fp))


def video_frame_hashes(video: Path, every: float = 4.0) -> list[int]:
    tmp = video.parent / "_fp_frames"
    tmp.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vf", f"fps=1/{every},scale=160:90",
                    str(tmp / "f_%05d.png")], check=True)
    out = [dhash(Image.open(p)) for p in sorted(tmp.glob("f_*.png"))]
    for p in tmp.glob("*"):
        p.unlink()
    tmp.rmdir()
    return out


def _title_grams(t: str) -> set[str]:
    w = re.findall(r"[a-z0-9]+", t.lower())
    return {" ".join(w[i:i + 3]) for i in range(max(1, len(w) - 2))}


def check(episode_id: str, thumbs: list[Path], video: Path | None, titles: list[str]) -> dict:
    fp = load()
    errors: list[str] = []
    new = {"thumbnails": {}, "frames": [], "titles": titles}

    # Thumbnails vs past + vs each other
    hashes = [dhash(Image.open(p)) for p in thumbs]
    for i, h in enumerate(hashes):
        for j in range(i):
            if hamming(h, hashes[j]) < THUMB_MIN_BITS:
                errors.append(f"thumbnail {thumbs[i].name} is too similar to {thumbs[j].name} (variants must differ)")
        for ep, past in fp["thumbnails"].items():
            if ep == episode_id:
                continue
            for name, ph in past.items():
                if hamming(h, int(ph)) < THUMB_MIN_BITS:
                    errors.append(f"thumbnail {thumbs[i].name} is too similar to {ep}/{name}")
        new["thumbnails"][thumbs[i].name] = str(h)

    # Video frames vs past episodes
    if video is not None:
        frames = video_frame_hashes(video)
        new["frames"] = [str(h) for h in frames]
        for ep, past in fp["frames"].items():
            if ep == episode_id or not past:
                continue
            past_i = [int(x) for x in past]
            shared = sum(1 for h in frames if any(hamming(h, p) < FRAME_MIN_BITS for p in past_i))
            if frames and shared / len(frames) > MAX_SHARED_FRAMES:
                errors.append(f"{shared}/{len(frames)} sampled frames look like {ep}: visuals are being reused")

    # Titles
    for t in titles:
        g = _title_grams(t)
        for ep, past in fp["titles"].items():
            if ep == episode_id:
                continue
            for pt in past:
                pg = _title_grams(pt)
                if g and pg and len(g & pg) / len(g | pg) > TITLE_MAX_JACCARD:
                    errors.append(f"title '{t}' is too close to past title '{pt}'")

    return {"passed": not errors, "errors": errors, "fingerprint": new}


def record(episode_id: str, fingerprint: dict) -> None:
    """Called once an episode is approved and published."""
    fp = load()
    fp["thumbnails"][episode_id] = fingerprint["thumbnails"]
    fp["frames"][episode_id] = fingerprint["frames"]
    fp["titles"][episode_id] = fingerprint["titles"]
    save(fp)


def shots_unique(shots: list[dict]) -> list[str]:
    """Inside one episode: the same image file may not be used for two shots."""
    seen: dict[str, str] = {}
    errs = []
    for s in shots:
        f = s.get("file")
        if not f or s.get("beat") == "tease":
            continue
        try:
            h = dhash(Image.open(f)) if Path(f).suffix.lower() in (".png", ".jpg", ".jpeg") else None
        except OSError:
            h = None
        key = str(h) if h is not None else f
        if key in seen:
            errs.append(f"shot {s['id']} reuses the image of shot {seen[key]}")
        seen[key] = s["id"]
    return errs
