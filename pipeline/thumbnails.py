"""Three thumbnail variants per episode for YouTube's Test & Compare (Studio, desktop).

Each variant follows the 3-element rule from config: one predator, one threat, an implied
action; 0-3 words; strong contrast; no blood. The images come from the episode's own hero
frames (or a dedicated AI still per concept), so thumbnails always match the video.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from . import config

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
TW, TH = config.channel()["thumbnails"]["size"]


def _cover(img: Image.Image) -> Image.Image:
    r = max(TW / img.width, TH / img.height)
    img = img.resize((int(img.width * r) + 1, int(img.height * r) + 1), Image.LANCZOS)
    x, y = (img.width - TW) // 2, (img.height - TH) // 2
    return img.crop((x, y, x + TW, y + TH))


def _pop(img: Image.Image) -> Image.Image:
    img = ImageEnhance.Contrast(img).enhance(1.25)
    img = ImageEnhance.Color(img).enhance(1.25)
    img = ImageEnhance.Sharpness(img).enhance(1.6)
    # vignette
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).ellipse([-TW * 0.15, -TH * 0.2, TW * 1.15, TH * 1.2], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(120))
    dark = Image.new("RGB", img.size, (0, 0, 0))
    return Image.composite(img, dark, mask)


def _text(img: Image.Image, text: str, corner: str = "left") -> Image.Image:
    if not text:
        return img
    d = ImageDraw.Draw(img)
    size = 150 if len(text) <= 10 else 118
    font = ImageFont.truetype(FONT, size)
    tw = d.textlength(text.upper(), font=font)
    x = 50 if corner == "left" else TW - tw - 50
    d.text((x, TH - size - 70), text.upper(), font=font, fill=(255, 221, 0), stroke_width=10, stroke_fill=(0, 0, 0))
    return img


def make_variants(script: dict, frame_paths: list[Path], outdir: Path) -> list[Path]:
    """frame_paths: one source image per concept (AI still made from the concept, or a hero frame)."""
    outdir.mkdir(parents=True, exist_ok=True)
    concepts = (script.get("thumbnail_concepts") or [{}] * 3)[:3]
    out = []
    for i, (concept, src) in enumerate(zip(concepts, frame_paths)):
        img = _pop(_cover(Image.open(src).convert("RGB")))
        img = _text(img, (concept.get("text") or "").strip(), "left" if i != 1 else "right")
        p = outdir / f"thumb_{'ABC'[i]}.jpg"
        img.save(p, quality=92, optimize=True)
        if p.stat().st_size > 2_000_000:    # YouTube limit is 2 MB
            img.save(p, quality=80, optimize=True)
        out.append(p)
    # contact sheet for the review issue
    sheet = Image.new("RGB", (TW, TH * len(out) // 2 + 20), (20, 20, 20))
    for i, p in enumerate(out):
        sheet.paste(Image.open(p).resize((TW // 2, TH // 2)), ((i % 2) * TW // 2, (i // 2) * TH // 2 + 10))
    sheet.save(outdir / "thumbs_contact_sheet.jpg", quality=85)
    return out


def concept_prompts(script: dict) -> list[str]:
    from .visuals import LOOK

    out = []
    for c in (script.get("thumbnail_concepts") or [])[:3]:
        out.append(f"dramatic close composition: {c.get('predator')} {c.get('predator_action', '')}, "
                   f"{c.get('threat')} {c.get('threat_reaction', '')}, {c.get('lighting', 'high-contrast light')}, "
                   f"eyes sharp, high contrast, clean background, space for text. {LOOK}")
    return out
