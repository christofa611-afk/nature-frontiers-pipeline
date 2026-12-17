"""Local placeholder frames: used in dry runs and as a visible 'MISSING' frame the reviewer will catch."""
from __future__ import annotations

import hashlib
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def make(shot: dict, outdir: Path, size=(1920, 1080)) -> Path:
    h = hashlib.md5(shot["id"].encode()).digest()
    top, bottom = (h[0] // 3, h[1] // 3 + 40, h[2] // 4), (h[3] // 2 + 60, h[4] // 2 + 50, h[5] // 3)
    img = Image.new("RGB", size)
    d = ImageDraw.Draw(img)
    for y in range(size[1]):
        a = y / size[1]
        d.line([(0, y), (size[0], y)], fill=tuple(int(top[i] * (1 - a) + bottom[i] * a) for i in range(3)))
    import random
    rng = random.Random(shot["id"])
    for _ in range(14):   # distinct shapes so perceptual hashes differ between placeholders
        x, y = rng.randrange(size[0]), rng.randrange(size[1])
        r = rng.randrange(60, 380)
        d.ellipse([x - r, y - r, x + r, y + r], fill=tuple(rng.randrange(256) for _ in range(3)))
    try:
        font = ImageFont.truetype(FONT, 34)
    except OSError:
        font = ImageFont.load_default()
    text = f"[{shot['kind'].upper()} {shot['id']}] {shot['prompt'][:160]}"
    lines, line = [], ""
    for w in text.split():
        if len(line) + len(w) > 70:
            lines.append(line)
            line = ""
        line += w + " "
    lines.append(line)
    for i, l in enumerate(lines[:5]):
        d.text((80, 80 + i * 46), l, font=font, fill=(255, 255, 255))
    p = outdir / f"{shot['id']}_placeholder.png"
    img.save(p)
    return p
