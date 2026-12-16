"""Narration in the OWNER'S voice. One audio file per beat, so timings are exact and dubbing can be
re-timed per beat.

providers.tts = owner (default). For each episode, in this order:
  1. Your recordings: voice/inbox/<episode_id>/*.wav|mp3|m4a (record from script.md, one file per
     chapter or one file for everything). They're transcribed with faster-whisper and split into
     beats automatically. Real recordings always win.
  2. Your cloned voice: Chatterbox (MIT, open-weight) on Kaggle's free GPU, conditioned on
     assets/voice/reference.wav (studio-cleaned with voicefx.clean_reference).
     providers.voice_accent: native keeps your accent; neutral_gb / neutral_us make a neutral read
     first and convert it to your voice's tone with Chatterbox voice conversion (English only;
     dubs always use the multilingual clone). Expressiveness follows each beat's
     delivery cue (hushed / tense / urgent ...). Used for English when NF_VOICE_MODE=clone and for
     every dubbed language.
Fallback providers (only if you switch providers.tts): edge (Microsoft neural voices) | kokoro.
Never a flat default voice on the owner's channel: if neither 1 nor 2 is available, produce stops.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path

from . import config

REFERENCE = next((p for p in sorted((config.ROOT / "assets" / "voice").glob("reference.*"))
                  if p.suffix.lower() in (".wav", ".mp3", ".m4a", ".flac")), config.ROOT / "assets" / "voice" / "reference.wav")
INBOX = config.ROOT / "voice" / "inbox"

EDGE_VOICES = {"en": "en-GB-RyanNeural", "de": "de-DE-ConradNeural", "fr": "fr-FR-HenriNeural",
               "es": "es-ES-AlvaroNeural", "ja": "ja-JP-KeitaNeural", "ko": "ko-KR-InJoonNeural"}


class VoiceMissing(RuntimeError):
    pass


def duration(path: Path) -> float:
    return float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]).strip())


def _provider() -> str:
    return os.environ.get("NF_TTS") or config.channel()["providers"]["tts"]


def voice_mode() -> str:
    """record = wait for your recordings; clone = use your cloned voice when no recording exists."""
    return os.environ.get("NF_VOICE_MODE", "clone")


def _dry(text: str, out: Path) -> Path:
    secs = max(1, len(text.split())) / config.channel()["long_form"]["words_per_minute"] * 60
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"sine=frequency=180:duration={secs:.2f}", "-af", "volume=0.05",
                    "-ar", "48000", "-ac", "1", str(out)], check=True)
    return out


def _norm(src: Path, out: Path) -> Path:
    """Studio polish on every narration clip (see voicefx.py)."""
    from .voicefx import polish
    return polish(src, out)


def accent() -> str:
    """native = your clone with your accent; neutral_gb / neutral_us = a neutral read converted to your voice's tone."""
    return os.environ.get("NF_VOICE_ACCENT") or config.channel()["providers"].get("voice_accent", "native")


NEUTRAL_SOURCE = {"neutral_gb": "en-GB-RyanNeural", "neutral_us": "en-US-AndrewNeural"}
RATE_BY_DELIVERY = {"hushed": "-12%", "tense": "-4%", "urgent": "+6%", "awe": "-10%", "warm": "-6%", "matter-of-fact": "-2%"}


def synth_batch(items: list[dict], outdir: Path, lang: str = "en") -> dict[str, Path]:
    """items: [{id, text, delivery}] -> {id: wav path}. Uses the owner's cloned voice."""
    outdir.mkdir(parents=True, exist_ok=True)
    todo = [it for it in items if not (outdir / f"{it['id']}.wav").exists()]
    if config.dry_run():
        for it in todo:
            _dry(it["text"], outdir / f"{it['id']}.wav")
    elif todo:
        prov = _provider()
        if prov == "owner" and lang == "en" and accent() in NEUTRAL_SOURCE:
            if not REFERENCE.exists():
                raise VoiceMissing("assets/voice/reference.wav is missing")
            # 1) neutral-accent read on the runner (free), 2) converted to your voice's tone on the GPU
            src_dir = outdir / "_neutral_src"
            src_dir.mkdir(exist_ok=True)
            for it in todo:
                _edge(it["text"], src_dir / f"{it['id']}.wav", "en", NEUTRAL_SOURCE[accent()],
                      RATE_BY_DELIVERY.get(it.get("delivery", ""), "-6%"))
            from .visuals import kaggle
            out = kaggle.run_job("vc", [{"id": it["id"], "src": f"{it['id']}.wav"} for it in todo], outdir,
                                 extra_files=[_ref_copy(outdir), *[src_dir / f"{it['id']}.wav" for it in todo]])
            for it in todo:
                f = next(out.rglob(f"{it['id']}.wav"), None)
                if f is None:
                    raise VoiceMissing(f"voice conversion returned no audio for {it['id']}")
                _norm(f, outdir / f"{it['id']}.wav")
        elif prov == "owner":
            if not REFERENCE.exists():
                raise VoiceMissing("assets/voice/reference.wav is missing: add 2-3 minutes of your clean speech")
            from .visuals import kaggle
            out = kaggle.run_job("voice", [{**it, "lang": lang} for it in todo], outdir,
                                 extra_files=[_ref_copy(outdir)])
            for it in todo:
                f = next(out.rglob(f"{it['id']}.wav"), None)
                if f is None:
                    raise VoiceMissing(f"voice worker returned no audio for {it['id']}")
                _norm(f, outdir / f"{it['id']}.wav")
        elif prov == "edge":
            for it in todo:
                _edge(it["text"], outdir / f"{it['id']}.wav", lang)
        else:
            raise VoiceMissing(f"unsupported voice provider {prov}")
    return {it["id"]: outdir / f"{it['id']}.wav" for it in items}


def _ref_copy(outdir: Path) -> Path:
    dest = outdir / "voice_reference.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(REFERENCE), "-ar", "24000", "-ac", "1", str(dest)],
                   check=True)
    return dest


def synth(text: str, out: Path, lang: str = "en", delivery: str = "warm") -> Path:
    return synth_batch([{"id": out.stem, "text": text, "delivery": delivery}], out.parent, lang)[out.stem]


def _edge(text: str, out: Path, lang: str, voice: str | None = None, rate: str = "-6%") -> Path:
    import edge_tts

    mp3 = out.with_suffix(".mp3")

    async def run():
        await edge_tts.Communicate(text, voice or EDGE_VOICES.get(lang, EDGE_VOICES["en"]), rate=rate).save(str(mp3))

    for attempt in range(4):
        try:
            asyncio.run(run())
            break
        except Exception:
            if attempt == 3:
                raise
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3), "-ar", "24000", "-ac", "1", str(out)], check=True)
    mp3.unlink(missing_ok=True)
    return out


def recordings_for(episode_id: str) -> list[Path]:
    d = INBOX / episode_id
    return sorted(p for p in d.glob("*") if p.suffix.lower() in (".wav", ".mp3", ".m4a", ".flac")) if d.exists() else []


def narrate_script(script: dict, outdir: Path, lang: str = "en", key: str = "narration") -> dict:
    """Voices every beat (+ the end bridge) and stores real durations on the script."""
    from .script import iter_beats

    beats = [b for _, _, b in iter_beats(script)]
    tease = {**script["end_tease"], "id": "tease"}
    recs = recordings_for(script["episode_id"]) if lang == "en" else []
    if recs and not config.dry_run():
        from .owner_voice import split_recordings
        paths = split_recordings(beats + [tease], recs, outdir, key)
    else:
        if lang == "en" and voice_mode() == "record" and not config.dry_run():
            raise VoiceMissing(f"waiting for your recording in voice/inbox/{script['episode_id']}/")
        paths = synth_batch([{"id": b["id"], "text": b[key], "delivery": b.get("delivery", "warm")}
                             for b in beats + [tease]], outdir, lang)
    sfx = "" if lang == "en" else f"_{lang}"
    for b in beats:
        b[f"tts_dur{sfx}"] = round(duration(paths[b["id"]]), 3)
        b[f"audio{sfx}"] = str(paths[b["id"]])
    t = script["end_tease"]
    t[f"tts_dur{sfx}"] = round(duration(paths["tease"]), 3)
    t[f"audio{sfx}"] = str(paths["tease"])
    return script
