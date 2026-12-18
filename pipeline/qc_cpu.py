"""CPU photoreal / subject check (CLIP ViT-B/32) for clips made outside the Kaggle worker.

Owner rule (Dec 17 2026): photoreal only, no cartoon/CGI/painting look, and the animal the narration names must be
on screen. Same labels as the GPU worker's check, small model so it runs on the GitHub runner.
"""
from __future__ import annotations

import os
from functools import lru_cache

STYLES = ["a real wildlife documentary photograph", "a cartoon", "an anime drawing", "an illustration",
          "a 3D render, CGI", "a painting", "a video game screenshot",
              "an AI image of an animal with deformed anatomy or extra legs", "a blurry smeared distorted image"]
PHOTOREAL_MIN = float(os.environ.get("NF_PHOTOREAL_MIN", "0.60"))  # coarse pre-filter; vision.py is the real realism gate
SUBJECT_MIN = float(os.environ.get("NF_SUBJECT_MIN", "0.50"))


@lru_cache(maxsize=1)
def _model():
    from transformers import CLIPModel, CLIPProcessor
    mid = "openai/clip-vit-base-patch32"
    return CLIPModel.from_pretrained(mid).eval(), CLIPProcessor.from_pretrained(mid)


def _probs(images, texts):
    import torch
    model, proc = _model()
    with torch.no_grad():
        x = proc(text=texts, images=images, return_tensors="pt", padding=True)
        return model(**x).logits_per_image.softmax(-1).mean(0)


def score_images(images, shot: dict) -> dict:
    photoreal = float(_probs(images, STYLES)[0])
    named = [sp for sp in shot.get("species", []) if sp.lower() in shot.get("prompt", "").lower()]
    subject = 1.0
    if named:
        labels = [f"a photo of a {sp}" for sp in named] + [
            "a photo of an empty landscape", "a photo of a river with no animals", "a photo of a person"]
        subject = float(_probs(images, labels)[: len(named)].sum())
    return {"photoreal": round(photoreal, 3), "subject": round(subject, 3),
            "pass": photoreal >= PHOTOREAL_MIN and subject >= SUBJECT_MIN, "total": round(photoreal + subject, 3)}


def score_video(path, shot: dict) -> dict:
    """Scores 3 frames (1/6, 1/2, 5/6 of the clip)."""
    return score_images(video_frames(path), shot)


def video_frames(path) -> list:
    """3 frames (1/6, 1/2, 5/6 of the clip) as PIL images."""
    import subprocess
    import tempfile
    from pathlib import Path

    from PIL import Image
    dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                         "-of", "csv=p=0", str(path)]).strip())
    imgs = []
    with tempfile.TemporaryDirectory() as td:
        for i, frac in enumerate((1 / 6, 1 / 2, 5 / 6)):
            out = Path(td) / f"f{i}.jpg"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{dur * frac:.2f}", "-i", str(path),
                            "-frames:v", "1", str(out)], check=True)
            imgs.append(Image.open(out).convert("RGB").copy())
    return imgs
