"""PAID test route: first frame -> Higgsfield API image-to-video (Kling / Seedance), same review gates.

Higgsfield is pay-as-you-go (USD balance, per second of video). It is OFF in normal production and only
runs when HIGGSFIELD_KEY ("key_id:key_secret") is set AND the owner has approved spending. A hard spend
cap (NF_HIGGSFIELD_MAX_USD, default 2.00) stops the run before it can spend more than that.

First frames come from Cloudflare (free) when its daily allowance is left, otherwise from a Higgsfield image
model. Every frame and every clip goes through the same CLIP prefilter + vision reviewer (realism >= 88,
correct anatomy, matches the scene) as the free route; anything that fails is deleted and never shown.
"""
from __future__ import annotations

import os
import random
import time
from pathlib import Path

import requests

VIDEO_MODEL = os.environ.get("NF_HIGGSFIELD_VIDEO_MODEL", "kling-video/v2.1/pro/image-to-video")
IMAGE_MODEL = os.environ.get("NF_HIGGSFIELD_IMAGE_MODEL", "bytedance/seedream/v4/text-to-image")
USD_PER_SECOND = float(os.environ.get("NF_HIGGSFIELD_USD_PER_S", "0.08"))   # conservative estimate for the cap
USD_PER_IMAGE = float(os.environ.get("NF_HIGGSFIELD_USD_PER_IMAGE", "0.04"))


class SpendCapReached(Exception):
    pass


def available() -> bool:
    return bool(os.environ.get("HIGGSFIELD_KEY", "").strip())


def _client():
    import higgsfield_client
    os.environ["HF_KEY"] = os.environ["HIGGSFIELD_KEY"].strip()   # the SDK reads HF_KEY (not our HF_TOKEN)
    return higgsfield_client


def _find_url(obj, exts: tuple[str, ...]) -> str | None:
    if isinstance(obj, str):
        return obj if obj.startswith("http") and obj.split("?")[0].lower().endswith(exts) else None
    if isinstance(obj, dict):
        for k in ("url", "video", "videos", "images", "image", "output", "outputs", "result"):
            if k in obj and (u := _find_url(obj[k], exts)):
                return u
        obj = list(obj.values())
    if isinstance(obj, (list, tuple)):
        for v in obj:
            if u := _find_url(v, exts):
                return u
    if isinstance(obj, dict) and obj.get("url"):
        return obj["url"]
    return None


def _download(url: str, dest: Path) -> Path:
    r = requests.get(url, timeout=300)
    r.raise_for_status()
    dest.write_bytes(r.content)
    return dest


class _Budget:
    def __init__(self):
        self.cap = float(os.environ.get("NF_HIGGSFIELD_MAX_USD", "2.00"))
        self.spent = 0.0

    def charge(self, usd: float):
        if self.spent + usd > self.cap:
            raise SpendCapReached(f"spend cap ${self.cap:.2f} reached (estimated ${self.spent:.2f} used)")
        self.spent += usd


def _still(hf, prompt: str, dest: Path, budget: _Budget) -> Path:
    from . import zerogpu
    if zerogpu.cf_available():
        try:
            return zerogpu.still(prompt, random.randint(1, 2**31 - 1), dest, tier="klein")
        except Exception as exc:  # noqa: BLE001  quota out or error -> paid image model
            print(f"  Cloudflare frame unavailable ({type(exc).__name__}); using Higgsfield image model", flush=True)
    budget.charge(USD_PER_IMAGE)
    res = hf.subscribe(IMAGE_MODEL, arguments={"prompt": prompt[:1500], "aspect_ratio": "16:9",
                                               "resolution": "2K"})
    url = _find_url(res, (".jpg", ".jpeg", ".png", ".webp")) or _find_url(res, ("",))
    if not url:
        raise RuntimeError(f"no image url in Higgsfield result keys {list(res)[:8] if isinstance(res, dict) else res}")
    _download(url, dest)
    from PIL import Image
    im = Image.open(dest).convert("RGB")
    w, h = im.size
    if abs(w / h - 16 / 9) > 0.02:
        ch = int(w * 9 / 16)
        im = im.crop((0, (h - ch) // 2, w, (h - ch) // 2 + ch))
    im.save(dest, quality=95)
    return dest


def generate(shots: list[dict], outdir: Path, max_clips: int = 3) -> dict:
    """Makes up to max_clips reviewed clips. Returns {'made': n, 'est_usd': x}. Fails are deleted."""
    from PIL import Image

    from .. import qc_cpu, vision
    hf, budget, made = _client(), _Budget(), 0
    todo = [s for s in shots if s["kind"] == "video" and not s.get("file")]
    print(f"  Higgsfield: {len(todo)} shots, video model {VIDEO_MODEL}, cap ${budget.cap:.2f}", flush=True)
    for s in todo:
        if made >= max_clips:
            break
        t = time.time()
        frame = outdir / f"{s['id']}_firstframe.jpg"
        try:
            sq, avoid = None, ""
            for _ in range(3):
                _still(hf, s["prompt"] + (f" Must avoid: {avoid}." if avoid else ""), frame, budget)
                img = Image.open(frame).convert("RGB")
                sq = qc_cpu.score_images([img], s)
                if sq["pass"]:
                    vr = vision.review([img], s)
                    sq, avoid = {**sq, "vision": vr, "pass": vr["pass"]}, vr.get("issues", "")[:300]
                if sq["pass"]:
                    break
            if not sq["pass"]:
                print(f"  {s['id']}: no first frame passed review {sq}", flush=True)
                continue
            dur = 5 if float(s["dur"]) <= 5 else 10
            budget.charge(dur * USD_PER_SECOND)
            res = hf.subscribe(VIDEO_MODEL, arguments={"image_url": hf.upload_file(str(frame)),
                                                       "prompt": s["prompt"][:1500], "duration": dur})
            url = _find_url(res, (".mp4", ".mov", ".webm"))
            if not url:
                print(f"  {s['id']}: no video url in result {str(res)[:300]}", flush=True)
                continue
            dest = _download(url, outdir / f"{s['id']}.mp4")
            qc = qc_cpu.score_video(dest, s)
            if qc["pass"]:
                vr = vision.review(qc_cpu.video_frames(dest), s)
                qc = {**qc, "vision": vr, "pass": vr["pass"]}
            if not qc["pass"]:
                print(f"  {s['id']}: clip REJECTED by review {qc}", flush=True)
                dest.unlink()
                continue
            s["file"], s["model"], s["qc"] = str(dest), f"Higgsfield {VIDEO_MODEL} (I2V)", qc
            made += 1
            print(f"  {s['id']}: Higgsfield clip PASSED review in {time.time() - t:.0f}s {qc}", flush=True)
        except SpendCapReached as exc:
            print(f"  {exc}", flush=True)
            break
        except Exception as exc:  # noqa: BLE001
            print(f"  {s['id']}: Higgsfield error {type(exc).__name__}: {str(exc)[:300]}", flush=True)
        finally:
            frame.unlink(missing_ok=True)
    print(f"  Higgsfield made {made} reviewed clips, estimated spend ${budget.spent:.2f}", flush=True)
    return {"made": made, "est_usd": round(budget.spent, 2)}
