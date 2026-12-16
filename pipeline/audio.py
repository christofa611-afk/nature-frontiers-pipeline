"""Audio layering, done in numpy for exact placement:

  narration  (per-beat files at their start times)
  ambient    (location bed per beat, crossfaded, -26 dB)
  music      (tension / calm / pulse / resolve beds, ducked ~11 dB under narration,
              dropped to silence one beat before the climax)
  sfx        (on shot cuts listed in the script)
Then loudness-normalised to -14 LUFS by ffmpeg.

Stems are kept separately so dubbed language tracks reuse the same ambience, music and SFX.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

from . import sound

SR = 48000


def _load(path: Path) -> np.ndarray:
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    data = data.mean(axis=1)
    if sr != SR:
        tmp = path.with_suffix(".48k.wav")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-ar", str(SR), "-ac", "1", str(tmp)],
                       check=True)
        data, _ = sf.read(str(tmp), dtype="float32")
    return data


def _loop_to(x: np.ndarray, n: int) -> np.ndarray:
    if len(x) == 0:
        return np.zeros(n, np.float32)
    reps = int(np.ceil(n / len(x)))
    return np.tile(x, reps)[:n]


def _place(track: np.ndarray, clip: np.ndarray, t: float, gain: float = 1.0):
    i = int(t * SR)
    j = min(len(track), i + len(clip))
    if i < len(track):
        track[i:j] += clip[: j - i] * gain


def _db(x: float) -> float:
    return 10 ** (x / 20)


def _bed(segments: list[tuple[float, float, str]], kind: str, total: int, fade: float = 1.5) -> tuple[np.ndarray, list]:
    """segments: (start, end, name). Consecutive equal names are merged; crossfades between beds."""
    track = np.zeros(total, np.float32)
    notes = []
    merged: list[list] = []
    for s, e, name in segments:
        if merged and merged[-1][2] == name:
            merged[-1][1] = e
        else:
            merged.append([s, e, name])
    for s, e, name in merged:
        path, note = sound.get(kind, name, e - s)
        notes.append({"kind": kind, "name": name, "file": str(path) if path else None, "license": note})
        if path is None:
            continue
        n = int((e - s + fade) * SR)
        clip = _loop_to(_load(path), n)
        f = int(fade * SR)
        env = np.ones(n, np.float32)
        env[:f] = np.linspace(0, 1, f)
        env[-f:] = np.linspace(1, 0, f)
        _place(track, clip * env, max(0, s - fade / 2))
    return track, notes


def build_stems(script: dict, shots: list[dict], outdir: Path) -> dict:
    from .script import iter_beats

    outdir.mkdir(parents=True, exist_ok=True)
    total = int(script["runtime_seconds"] * SR) + SR
    beats = [b for _, _, b in iter_beats(script)]
    tease = script["end_tease"]

    # Narration
    narr = np.zeros(total, np.float32)
    for b in beats + [tease]:
        _place(narr, _load(Path(b["audio"])), b["start"] + 0.15)

    # Ambient
    amb_segments = [(b["start"], b["start"] + b["dur"], b.get("ambient", "savanna")) for b in beats]
    amb_segments.append((tease["start"], script["runtime_seconds"], beats[-1].get("ambient", "savanna")))
    ambient, notes = _bed(amb_segments, "ambient", total)
    ambient *= _db(-26) / (np.abs(ambient).max() + 1e-9)

    # Music: silence for one beat before the climax ("the river goes quiet")
    climax_idx = next((i for i, b in enumerate(beats) if b.get("climax")), None)
    mus_segments = []
    for i, b in enumerate(beats):
        name = b.get("music", "calm")
        if climax_idx is not None and i == climax_idx - 1:
            name = "silence"
        mus_segments.append((b["start"], b["start"] + b["dur"], name))
    mus_segments.append((tease["start"], script["runtime_seconds"], "resolve"))
    music, mnotes = _bed(mus_segments, "music", total, fade=2.0)
    music *= _db(-18) / (np.abs(music).max() + 1e-9)
    notes += mnotes

    # Duck music under narration (envelope follower, 11 dB)
    win = int(0.25 * SR)
    env = np.convolve(np.abs(narr), np.ones(win) / win, mode="same")
    duck = np.where(env > 0.01, _db(-11), 1.0).astype(np.float32)
    duck = np.convolve(duck, np.ones(win) / win, mode="same").astype(np.float32)
    music *= duck

    # SFX on cuts
    sfx = np.zeros(total, np.float32)
    for s in shots:
        for name in s.get("sfx", [])[:2]:
            path, note = sound.get("sfx", name)
            if path:
                _place(sfx, _load(path), s["start"], _db(-14))
                notes.append({"kind": "sfx", "name": name, "file": str(path), "license": note})

    stems = {}
    for name, arr in (("narration", narr), ("ambient", ambient), ("music", music), ("sfx", sfx)):
        p = outdir / f"stem_{name}.wav"
        sf.write(p, arr, SR)
        stems[name] = str(p)
    stems["notes"] = notes
    return stems


def mixdown(stems: dict, out: Path, narration: str | None = None) -> Path:
    """Sum stems (optionally swapping the narration stem for a dubbed one) and normalise to -14 LUFS."""
    arrs = [_load(Path(narration or stems["narration"]))]
    for k in ("ambient", "music", "sfx"):
        arrs.append(_load(Path(stems[k])))
    n = max(len(a) for a in arrs)
    mix = np.zeros(n, np.float32)
    for a in arrs:
        mix[: len(a)] += a
    mix /= max(1.0, np.abs(mix).max() / 0.95)
    raw = out.with_suffix(".raw.wav")
    sf.write(raw, mix, SR)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-af",
                    "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", str(SR), "-ac", "2", str(out)], check=True)
    raw.unlink()
    return out
