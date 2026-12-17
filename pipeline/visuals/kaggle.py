"""Runs GPU jobs on Kaggle's free GPU quota (about 30 GPU-hours a week).

GitHub-hosted runners have no GPU, so the pipeline ships a job (visuals or voice) to a Kaggle
notebook (workers/kaggle_gpu_worker.py), waits for it, and downloads the results.

Env: KAGGLE_USERNAME, KAGGLE_KEY (from kaggle.com > Settings > API).
Kaggle's free tier is a shared, best-effort resource: sessions are capped (~9-12 h), queues happen,
and the weekly quota is not enough for 26-30 minutes of AI video a week. The planner therefore
only asks for video on hero shots and uses stills with camera moves elsewhere.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from .. import config

WORKER = config.ROOT / "workers" / "kaggle_gpu_worker.py"


def _kaggle(*args: str) -> str:
    return subprocess.run(["kaggle", *args], check=True, capture_output=True, text=True).stdout


def run_job(kind: str, items: list[dict], outdir: Path, extra_files: list[Path] = (), timeout_hours: float = 8.0,
            extra: dict | None = None) -> Path:
    """Uploads job.json (+ extra files) as a private dataset, runs the worker, returns the output folder."""
    user = os.environ["KAGGLE_USERNAME"]
    if os.environ.get("NF_FORCE_LOCAL") == "1":   # Kaggle GPU quota used up: go straight to the runner CPU
        d = outdir / f"kaggle_{kind}" / "data"
        shutil.rmtree(d.parent, ignore_errors=True)
        d.mkdir(parents=True)
        (d / "job.json").write_text(json.dumps({"kind": kind, "items": items, **(extra or {})}))
        for f in extra_files:
            shutil.copy(f, d / f.name)
        return run_local(d)
    tag = hashlib.md5(f"{outdir}{kind}{time.time()}".encode()).hexdigest()[:8]
    slug = f"nf-{kind}-{tag}"
    job = outdir / f"kaggle_{kind}"
    shutil.rmtree(job, ignore_errors=True)
    (job / "data").mkdir(parents=True)
    (job / "kernel").mkdir()
    (job / "data" / "job.json").write_text(json.dumps({"kind": kind, "items": items, **(extra or {})}))
    for f in extra_files:
        shutil.copy(f, job / "data" / f.name)
    (job / "data" / "dataset-metadata.json").write_text(json.dumps(
        {"title": slug, "id": f"{user}/{slug}", "licenses": [{"name": "other"}], "isPrivate": True}))
    _kaggle("datasets", "create", "-p", str(job / "data"), "-q")

    shutil.copy(WORKER, job / "kernel" / "worker.py")
    (job / "kernel" / "kernel-metadata.json").write_text(json.dumps({
        "id": f"{user}/{slug}-run", "title": f"{slug}-run", "code_file": "worker.py",
        "language": "python", "kernel_type": "script", "is_private": True,
        "enable_gpu": True, "enable_internet": True, "dataset_sources": [f"{user}/{slug}"],
    }))
    time.sleep(45)   # dataset processing
    _kaggle("kernels", "push", "-p", str(job / "kernel"))

    deadline = time.time() + timeout_hours * 3600
    t0, last = time.time(), ""
    qmax = float(os.environ.get("NF_KAGGLE_QUEUE_MAX_MIN", "0") or 0) * 60
    while time.time() < deadline:
        time.sleep(90)
        status = _kaggle("kernels", "status", f"{user}/{slug}-run").lower()
        if status != last or int(time.time() - t0) % 900 < 90:
            print(f"  kaggle {kind} ({len(items)} items) after {(time.time() - t0) / 60:.0f} min: {status.strip()[-60:]}",
                  flush=True)
            last = status
        if "complete" in status:
            break
        if qmax and "queued" in status and time.time() - t0 > qmax:
            print(f"  Kaggle kept the {kind} job queued for {qmax / 60:.0f} min: running it on this machine's CPU",
                  flush=True)
            try:
                _kaggle("kernels", "delete", f"{user}/{slug}-run", "-y")
            except subprocess.CalledProcessError:
                pass
            _cleanup(user, slug)
            return run_local(job / "data")
        if "error" in status or "cancel" in status:
            _show_log(user, slug, job)
            _cleanup(user, slug)
            raise RuntimeError(f"Kaggle {kind} worker failed: {status}")
    else:
        _cleanup(user, slug)
        raise TimeoutError(f"Kaggle {kind} worker did not finish in time")
    out = job / "out"
    _kaggle("kernels", "output", f"{user}/{slug}-run", "-p", str(out))
    for z in out.glob("*.zip"):
        zipfile.ZipFile(z).extractall(out)
    _cleanup(user, slug)
    return out


def _cleanup(user: str, slug: str) -> None:
    try:   # don't leave the owner's voice sample sitting in a dataset
        _kaggle("datasets", "delete", f"{user}/{slug}", "-y")
    except subprocess.CalledProcessError:
        pass


def _show_log(user: str, slug: str, job: Path) -> None:
    """Prints the tail of the Kaggle kernel log so failures can be diagnosed from the Actions log."""
    d = job / "errlog"
    try:
        subprocess.run(["kaggle", "kernels", "output", f"{user}/{slug}-run", "-p", str(d)], capture_output=True, timeout=300)
        for f in d.glob("*.log"):
            try:
                text = "".join(e.get("data", "") for e in json.loads(f.read_text()))
            except Exception:  # noqa: BLE001
                text = f.read_text()
            print(f"---- Kaggle log tail ({f.name}) ----\n{text[-6000:]}\n----", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"could not fetch Kaggle log: {exc}", flush=True)


def generate(shots: list[dict], outdir: Path, max_video: int | None = None) -> None:
    prov, pol = config.channel()["providers"], config.channel()["policy"]
    if pol.get("image_to_video") and not prov.get("kaggle_i2v_ready"):
        # Owner rule: image-to-video only. Until the Kaggle worker's I2V model is verified, Kaggle makes no clips.
        print("  Kaggle made 0 clips (image-to-video rule: Kaggle I2V model not enabled yet)", flush=True)
        return
    if max_video is None:   # the daily GPU time budget is the real limit; give the worker every pending scene
        max_video = int(os.environ.get("NF_MAX_VIDEO_SHOTS", "0")) or len(shots)
    # One daily slice of GPU time that fits inside the 6-hour GitHub job (Kaggle ~30 h/week = ~4.3 h/day).
    budget = float(os.environ.get("NF_GPU_BUDGET_S", 4 * 3600))
    out = run_job("visuals", [{k: s.get(k) for k in ("id", "kind", "prompt", "negative", "dur", "species")} for s in shots], outdir,
                  timeout_hours=budget / 3600 + 0.6,
                  extra={"max_video": max_video, "budget_s": budget,
                         "i2v": bool(config.channel()["policy"].get("image_to_video")),
                         "video_only": bool(config.channel()["policy"].get("video_only"))})
    manifest = json.loads((out / "manifest.json").read_text()) if (out / "manifest.json").exists() else {}
    print(f"  Kaggle made {sum(1 for v in manifest.values() if 'I2V' in str(v.get('model', '')) or 'Wan' in str(v.get('model', '')))} clips", flush=True)
    for s in shots:
        for ext in (".mp4", ".png", ".jpg"):
            f = next(out.rglob(f"{s['id']}{ext}"), None)
            if f:
                dest = outdir / f.name
                shutil.move(str(f), dest)
                s["file"] = str(dest)
                s["model"] = manifest.get(s["id"], {}).get("model", "open-weight")
                if manifest.get(s["id"], {}).get("qc"):
                    s["qc"] = manifest[s["id"]]["qc"]
                if ext != ".mp4" and s["kind"] == "video":
                    s["kind"] = "image"   # worker fell back to a still (quota/time)
                break


def run_local(data_dir: Path) -> Path:
    """CPU fallback: runs the same worker on the GitHub runner in an isolated venv (slow, but no queue)."""
    job = json.loads((data_dir / "job.json").read_text())
    kind = "voice" if job["kind"] in ("voice", "vc") else "visuals"
    venv = Path(f"/tmp/nf-venv-{kind}")
    py = venv / "bin" / "python"
    if not py.exists():
        subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
        pip = [str(py), "-m", "pip", "install", "-q"]
        cpu = ["--index-url", "https://download.pytorch.org/whl/cpu"]
        if kind == "voice":
            subprocess.run(pip + ["torch==2.6.0", "torchaudio==2.6.0", *cpu], check=True)
            subprocess.run(pip + ["chatterbox-tts"], check=True)
        else:
            subprocess.run(pip + ["torch", *cpu], check=True)
            subprocess.run(pip + ["diffusers", "transformers", "accelerate", "safetensors", "huggingface_hub",
                                  "sentencepiece", "pillow"], check=True)
    out = data_dir.parent / "out"
    out.mkdir(exist_ok=True)
    env = {**os.environ, "NF_WORKER_IN": str(data_dir), "NF_WORKER_OUT": str(out), "NF_DEVICE": "cpu",
           "NF_GPU_BUDGET_S": "14400"}
    t = time.time()
    subprocess.run([str(py), str(WORKER)], env=env, check=True)
    print(f"  local CPU {kind} job done in {(time.time() - t) / 60:.0f} min", flush=True)
    return out
