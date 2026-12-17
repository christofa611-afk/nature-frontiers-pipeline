"""Stage checkpoints on a private draft release, so a run that dies (runner lost, timeout) resumes
where it stopped instead of re-doing hours of GPU work. Also logs time + free memory per stage."""
from __future__ import annotations

import os
import shutil
import subprocess
import tarfile
import time
from pathlib import Path

import requests

from . import config

T0 = time.time()


def stage(name: str) -> None:
    try:
        mem = subprocess.run(["free", "-m"], capture_output=True, text=True).stdout.splitlines()[1].split()
        m = f"mem used {mem[2]}/{mem[1]} MB"
    except Exception:  # noqa: BLE001
        m = ""
    print(f"[{(time.time() - T0) / 60:6.1f} min] STAGE {name} {m}", flush=True)


def _on() -> bool:
    return bool(os.environ.get("GITHUB_TOKEN")) and not config.dry_run()


def _release(episode_id: str, create: bool = False) -> dict | None:
    from .review import API, _h, _repo
    tag = f"ckpt-{episode_id}"
    r = requests.get(f"{API}/repos/{_repo()}/releases?per_page=100", headers=_h(), timeout=60)
    r.raise_for_status()
    rel = next((x for x in r.json() if x["tag_name"] == tag), None)
    if rel is None and create:
        rel = requests.post(f"{API}/repos/{_repo()}/releases", headers=_h(), timeout=60, json={
            "tag_name": tag, "name": f"Checkpoint {episode_id}", "draft": True,
            "body": "Internal resume checkpoint. Not published anywhere."}).json()
    return rel


def save(episode_id: str, name: str, folder: Path) -> None:
    if config.dry_run() or not folder.exists():
        return
    from . import r2
    if r2.configured():
        try:
            n = r2.sync_up(folder, f"episodes/{episode_id}/{name}")
            print(f"  checkpoint saved to R2: {name} ({n} new files)", flush=True)
            return
        except Exception as exc:  # noqa: BLE001  fall back to the release checkpoint
            print(f"  R2 save failed ({type(exc).__name__}: {exc}); using the release checkpoint", flush=True)
    if not _on():
        return
    from .review import _h
    try:
        tar = folder.parent / f"{name}.tar"
        with tarfile.open(tar, "w") as t:
            t.add(folder, arcname=name)
        rel = _release(episode_id, create=True)
        for a in rel.get("assets", []):
            if a["name"] == tar.name:
                requests.delete(a["url"], headers=_h(), timeout=60)
        with open(tar, "rb") as fh:
            requests.post(rel["upload_url"].split("{")[0], headers={**_h(), "Content-Type": "application/octet-stream"},
                          params={"name": tar.name}, data=fh, timeout=3600).raise_for_status()
        tar.unlink()
        print(f"  checkpoint saved: {name}", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"  checkpoint {name} not saved: {exc}", flush=True)


def restore(episode_id: str, name: str, parent: Path) -> bool:
    if config.dry_run():
        return False
    from . import r2
    if r2.configured():
        try:
            n = r2.sync_down(f"episodes/{episode_id}/{name}", parent / name)
            if n or (parent / name).exists():
                print(f"  checkpoint restored from R2: {name} ({n} files)", flush=True)
                return True
        except Exception as exc:  # noqa: BLE001
            print(f"  R2 restore failed ({type(exc).__name__}: {exc}); trying the release checkpoint", flush=True)
    if not _on():
        return False
    from .review import _h
    try:
        rel = _release(episode_id)
        a = next((a for a in (rel or {}).get("assets", []) if a["name"] == f"{name}.tar"), None)
        if not a:
            return False
        tar = parent / f"{name}.tar"
        with requests.get(a["url"], headers={**_h(), "Accept": "application/octet-stream"}, stream=True,
                          timeout=3600) as r:
            r.raise_for_status()
            with open(tar, "wb") as fh:
                shutil.copyfileobj(r.raw, fh)
        with tarfile.open(tar) as t:
            t.extractall(parent, filter="data")
        tar.unlink()
        print(f"  checkpoint restored: {name}", flush=True)
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"  checkpoint {name} not restored: {exc}", flush=True)
        return False
