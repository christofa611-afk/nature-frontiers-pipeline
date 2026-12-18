"""Free extra clips: Cloudflare Workers AI still -> Hugging Face ZeroGPU image-to-video (Wan 2.2 I2V A14B).

Zero cost: Workers AI free plan (10,000 neurons/day) makes the first frame; a public ZeroGPU Space turns it into
real AI motion using the owner's free HF daily GPU quota (5 min/day, about 5 clips). Stills are ONLY the
first frame of an AI video; they are never used as footage (video-only rule). Every still and every clip is
checked for photorealism and subject before it is kept.

Needs secrets CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN (Workers AI: Read/Edit) and HF_TOKEN (read).
If NF_WORKER_URL + NF_WORKER_KEY are set, stills come from the owner's nf-brain Worker instead of the REST API.
"""
from __future__ import annotations

import base64
import os
import random
import shutil
import time
from pathlib import Path

import requests

from .. import config

DEFAULT_SPACES = ["zerogpu-aoti/wan2-2-fp8da-aoti-faster"]   # Wan 2.2 I2V A14B (Apache-2.0 weights)


class QuotaExhausted(Exception):
    pass


def cf_available() -> bool:
    return bool((os.environ.get("CLOUDFLARE_ACCOUNT_ID") and os.environ.get("CLOUDFLARE_API_TOKEN")) or
                (os.environ.get("NF_WORKER_URL") and os.environ.get("NF_WORKER_KEY")))


def available() -> bool:
    cf = (os.environ.get("CLOUDFLARE_ACCOUNT_ID") and os.environ.get("CLOUDFLARE_API_TOKEN")) or \
         (os.environ.get("NF_WORKER_URL") and os.environ.get("NF_WORKER_KEY"))
    return bool(cf and os.environ.get("HF_TOKEN")) and "zerogpu" in config.channel()["providers"].get("extra_video", [])


STILL_MODELS = {   # Cloudflare-hosted, chosen by a side-by-side photorealism bake-off (Dec 18 2026)
    "klein": "@cf/black-forest-labs/flux-2-klein-4b",   # ~90 neurons/frame: ~100 free frames a day (workhorse)
    "phoenix": "@cf/leonardo/phoenix-1.0",              # ~1,700 neurons: hero shots and thumbnails only
    "schnell": "@cf/black-forest-labs/flux-1-schnell",  # fallback
    # candidates under test (strict-review bake-off, scripts/still_review.py)
    "klein9b": "@cf/black-forest-labs/flux-2-klein-9b",
    "dev": "@cf/black-forest-labs/flux-2-dev",
    "lucid": "@cf/leonardo/lucid-origin",
}


def _cf_run(model: str, body: dict) -> bytes:
    url = (f"https://api.cloudflare.com/client/v4/accounts/{os.environ['CLOUDFLARE_ACCOUNT_ID'].strip()}"
           f"/ai/run/{model}")
    h = {"Authorization": f"Bearer {os.environ['CLOUDFLARE_API_TOKEN'].strip()}"}
    r = requests.post(url, timeout=180, headers=h, json=body)
    if r.status_code >= 400 and r.status_code != 429:   # some models only take multipart form data
        r = requests.post(url, timeout=180, headers=h, files={k: (None, str(v)) for k, v in body.items()})
    if r.status_code == 429 or ("neurons" in r.text.lower() and r.status_code >= 400):
        raise QuotaExhausted("Cloudflare Workers AI daily free allocation used")
    if r.headers.get("content-type", "").startswith("image/"):
        return r.content
    if r.status_code >= 400:
        try:
            errs = [(e.get("code"), e.get("message")) for e in r.json().get("errors", [])]
        except ValueError:
            errs = r.text[:200]
        print(f"  Cloudflare said {r.status_code}: {errs}", flush=True)
    r.raise_for_status()
    return base64.b64decode(r.json()["result"]["image"])


def still(prompt: str, seed: int, dest: Path, tier: str = "klein") -> Path:
    """Photoreal 16:9 first frame (1024x576). Never footage on its own: it is the start of an image-to-video clip."""
    from PIL import Image
    tagged = f"{prompt[:1900]} [v{seed % 100000}]"
    if os.environ.get("NF_WORKER_URL"):
        r = requests.post(os.environ["NF_WORKER_URL"].rstrip("/") + "/still", timeout=120,
                          headers={"Authorization": f"Bearer {os.environ['NF_WORKER_KEY']}"},
                          json={"prompt": prompt, "seed": seed})
        r.raise_for_status()
        raw = r.content
    else:
        raw = None
        for name in ([tier] if tier in STILL_MODELS else []) + ["klein", "schnell"]:
            model = STILL_MODELS[name]
            body = {"prompt": tagged, "steps": 8} if name == "schnell" else \
                {"prompt": tagged, "width": 1024, "height": 576, "steps": 25 if name == "phoenix" else 8}
            try:
                raw = _cf_run(model, body)
                break
            except QuotaExhausted:
                if name == "schnell":
                    raise
            except requests.HTTPError:
                continue
        if raw is None:
            raise QuotaExhausted("no Cloudflare image model answered")
    tmp = dest.with_suffix(".raw")
    tmp.write_bytes(raw)
    im = Image.open(tmp).convert("RGB")
    w, h = im.size
    if abs(w / h - 16 / 9) > 0.02:
        ch = int(w * 9 / 16)
        im = im.crop((0, (h - ch) // 2, w, (h - ch) // 2 + ch))
    im.save(dest, quality=95)
    tmp.unlink()
    return dest


def _i2v(client, image: Path, prompt: str, negative: str, seconds: float, seed: int) -> Path:
    from gradio_client import handle_file
    try:
        res = client.predict(handle_file(str(image)), prompt[:800], 4, negative, seconds, 1, 1, seed, False,
                             api_name="/generate_video")
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).lower()
        if "quota" in msg or "zerogpu" in msg and "exceed" in msg:
            raise QuotaExhausted(str(exc)[:200]) from exc
        raise
    video = res[0] if isinstance(res, (list, tuple)) else res
    if isinstance(video, dict):
        video = video.get("video") or video.get("path")
    return Path(video)


def generate(shots: list[dict], outdir: Path, max_clips: int | None = None) -> int:
    """Fills shot['file'] for as many pending video shots as today's free quota allows. Returns clips made."""
    from gradio_client import Client

    from .. import qc_cpu, vision
    spaces = config.channel()["providers"].get("zerogpu_spaces") or DEFAULT_SPACES
    client = None
    for sp in spaces:
        try:
            client = Client(sp, token=os.environ["HF_TOKEN"], verbose=False)
            print(f"  ZeroGPU space: {sp}", flush=True)
            break
        except Exception as exc:  # noqa: BLE001
            print(f"  ZeroGPU space {sp} unavailable: {type(exc).__name__}", flush=True)
    if client is None:
        return 0
    made, fails = 0, 0
    max_clips = max_clips or int(os.environ.get("NF_ZEROGPU_MAX", "12"))
    todo = [s for s in shots if s["kind"] == "video" and not s.get("file")]
    print(f"  ZeroGPU: {len(todo)} video shots pending, up to {max_clips} today", flush=True)
    for s in todo:
        if made >= max_clips or fails >= 3:
            break
        t = time.time()
        try:
            # first frame: up to 3 seeds until the STILL itself passes the photoreal/subject check
            frame, sq = outdir / f"{s['id']}_firstframe.jpg", None
            avoid = ""
            for k in range(4):   # the reviewer's notes steer each retry; the last try uses the premium model
                seed = random.randint(1, 2**31 - 1)
                still(s["prompt"] + (f" Must avoid: {avoid}." if avoid else ""), seed, frame,
                      tier="phoenix" if k == 3 else "klein")
                from PIL import Image
                img = Image.open(frame).convert("RGB")
                sq = qc_cpu.score_images([img], s)
                if sq["pass"]:
                    vr = vision.review([img], s)
                    sq = {**sq, "vision": vr, "pass": vr["pass"]}
                    avoid = vr.get("issues", "")[:300]
                if sq["pass"]:
                    break
            if not sq["pass"]:
                print(f"  {s['id']}: no photoreal first frame after 4 tries {sq}", flush=True)
                fails += 1
                continue
            vid = _i2v(client, frame, s["prompt"], s["negative"], min(5.0, max(2.0, float(s["dur"]) + 0.3)), seed)
            dest = outdir / f"{s['id']}.mp4"
            shutil.copy(vid, dest)
            qc = qc_cpu.score_video(dest, s)
            if qc["pass"]:
                vr = vision.review(qc_cpu.video_frames(dest), s)
                qc = {**qc, "vision": vr, "pass": vr["pass"]}
            if not qc["pass"]:
                print(f"  {s['id']}: clip failed photoreal/subject check {qc}; left for the GPU worker", flush=True)
                dest.unlink()
                fails += 1
                continue
            s["file"], s["model"], s["qc"] = str(dest), "Wan2.2-I2V-A14B (ZeroGPU) + FLUX.1-schnell frame", qc
            made += 1
            fails = 0
            print(f"  {s['id']}: ZeroGPU clip OK in {time.time() - t:.0f}s {qc}", flush=True)
        except QuotaExhausted as exc:
            print(f"  free quota used for today: {exc}", flush=True)
            break
        except Exception as exc:  # noqa: BLE001  a flaky public Space must never stop the episode
            print(f"  {s['id']}: ZeroGPU error {type(exc).__name__}: {str(exc)[:200]}", flush=True)
            fails += 1
        finally:
            for f in outdir.glob(f"{s['id']}_firstframe.jpg"):
                f.unlink()
    print(f"  ZeroGPU made {made} clips", flush=True)
    return made
