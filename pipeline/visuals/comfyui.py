"""Optional: send shots to your own ComfyUI server (a home GPU or a rented one).

Env: COMFYUI_URL (e.g. https://my-gpu.example.com), COMFYUI_IMAGE_WORKFLOW / COMFYUI_VIDEO_WORKFLOW:
paths to API-format workflow JSON files exported from ComfyUI, where the positive prompt node's
text is the literal string {{PROMPT}} and the negative prompt is {{NEGATIVE}}.
This is the upgrade path when free Kaggle quota is not enough.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import requests


def _run(workflow_path: str, shot: dict, outdir: Path, ext: str) -> str | None:
    base = os.environ["COMFYUI_URL"].rstrip("/")
    wf = Path(workflow_path).read_text().replace("{{PROMPT}}", json.dumps(shot["prompt"])[1:-1]) \
        .replace("{{NEGATIVE}}", json.dumps(shot["negative"])[1:-1])
    pid = requests.post(f"{base}/prompt", json={"prompt": json.loads(wf)}, timeout=60).json()["prompt_id"]
    for _ in range(360):
        time.sleep(5)
        hist = requests.get(f"{base}/history/{pid}", timeout=60).json()
        if pid in hist:
            for node in hist[pid]["outputs"].values():
                for f in node.get("images", []) + node.get("gifs", []) + node.get("videos", []):
                    data = requests.get(f"{base}/view", params=f, timeout=300).content
                    dest = outdir / f"{shot['id']}{ext}"
                    dest.write_bytes(data)
                    return str(dest)
    return None


def generate(shots: list[dict], outdir: Path) -> None:
    for s in shots:
        if s["kind"] == "video" and os.environ.get("COMFYUI_VIDEO_WORKFLOW"):
            s["file"] = _run(os.environ["COMFYUI_VIDEO_WORKFLOW"], s, outdir, ".mp4")
            s["model"] = "comfyui-video"
        if not s.get("file"):
            s["file"] = _run(os.environ["COMFYUI_IMAGE_WORKFLOW"], s, outdir, ".png")
            s["model"] = "comfyui-image"
            if s["kind"] == "video":
                s["kind"] = "image"
