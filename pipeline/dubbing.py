"""Dubbed audio tracks for YouTube Multi-language audio (de, fr, ja, ko, es by default), voiced
with the owner's cloned voice (Chatterbox multilingual), so every language sounds like the channel.

Each beat is translated, voiced, and time-fitted into the same slot as the English line
(speeding up at most 1.2x), then mixed with the SAME ambience/music/SFX stems.
YouTube's public API has no endpoint for adding audio tracks, so the files are attached to the
review issue and added in Studio (Video > Languages > Add language > Add audio).
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

from . import audio, config, llm, tts
from .seo import LANG_NAMES


def translate_beats(script: dict, lang: str) -> None:
    from .script import iter_beats

    items = [(b["id"], b["narration"]) for _, _, b in iter_beats(script)] + [("tease", script["end_tease"]["narration"])]
    out: dict[str, str] = {}
    for i in range(0, len(items), 40):
        chunk = items[i:i + 40]
        res = llm.complete_json(
            f"Translate these documentary narration lines into natural spoken {LANG_NAMES.get(lang, lang)} for "
            f"a native audience. Keep each line about the same length or shorter, keep numbers, keep the "
            f"tense short style. Return JSON {{id: translation}}.\n" + json.dumps(dict(chunk), ensure_ascii=False),
            temperature=0.3)
        out.update(res)
    for _, _, b in iter_beats(script):
        b[f"narration_{lang}"] = out.get(b["id"], b["narration"])
    script["end_tease"][f"narration_{lang}"] = out.get("tease", script["end_tease"]["narration"])


def _fit(path: Path, slot: float) -> Path:
    d = tts.duration(path)
    if d <= slot or slot <= 0:
        return path
    tempo = min(1.2, d / slot)
    fitted = path.with_name(path.stem + "_fit.wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-af", f"atempo={tempo:.3f}", str(fitted)],
                   check=True)
    return fitted


def dub(script: dict, stems: dict, lang: str, outdir: Path) -> Path:
    from .script import iter_beats

    translate_beats(script, lang)
    voice_dir = outdir / lang
    voice_dir.mkdir(parents=True, exist_ok=True)
    total = int(script["runtime_seconds"] * audio.SR) + audio.SR
    narr = np.zeros(total, np.float32)
    beats = [b for _, _, b in iter_beats(script)] + [script["end_tease"]]
    paths = tts.synth_batch([{"id": b.get("id", "tease"), "text": b[f"narration_{lang}"],
                              "delivery": b.get("delivery", "warm")} for b in beats], voice_dir, lang)
    for b in beats:
        p = _fit(paths[b.get("id", "tease")], b["dur"] - 0.3)
        audio._place(narr, audio._load(p), b["start"] + 0.15)
    stem = outdir / f"stem_narration_{lang}.wav"
    sf.write(stem, narr, audio.SR)
    wav = audio.mixdown(stems, outdir / f"audio_{lang}.wav", narration=str(stem))
    m4a = outdir / f"audio_{lang}.m4a"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-c:a", "aac", "-b:a", "192k", str(m4a)],
                   check=True)
    wav.unlink()
    return m4a


def dub_all(script: dict, stems: dict, outdir: Path) -> dict:
    res = {}
    for lang in config.channel()["markets"]["dubbed_audio"]:
        try:
            res[lang] = str(dub(script, stems, lang, outdir))
        except Exception as exc:     # a failed language must not block the episode
            res[lang] = f"FAILED: {exc}"
    return res
