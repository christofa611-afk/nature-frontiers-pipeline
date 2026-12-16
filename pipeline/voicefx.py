"""Studio voice processing (ffmpeg only, free).

clean_reference()  heavy chain for the owner's raw sample: high-pass, spectral noise reduction,
                   mud cut, presence lift, air shelf, de-esser, compression, downward expander
                   (silences between words), normalised to -20 LUFS.
polish()           light chain for every generated or recorded narration clip so all episodes
                   sound the same: high-pass, gentle denoise, de-esser, compression.
Accent is NOT changed here; see tts.py (providers.voice_accent).
"""
from __future__ import annotations

import subprocess
from pathlib import Path

STUDIO_CHAIN = (
    "highpass=f=80,afftdn=nr=20:nf=-60:tn=1,"
    "equalizer=f=250:t=q:w=1.2:g=-2,equalizer=f=3200:t=q:w=1.5:g=2,highshelf=f=10000:g=1.5,"
    "deesser=i=0.4,acompressor=threshold=-24dB:ratio=3:attack=6:release=150:makeup=2,"
    "agate=threshold=-46dB:ratio=4:range=-30dB:attack=8:release=250,loudnorm=I=-20:TP=-2:LRA=9"
)
POLISH_CHAIN = (
    "highpass=f=70,afftdn=nr=8:nf=-65,equalizer=f=250:t=q:w=1.2:g=-1.5,equalizer=f=3200:t=q:w=1.5:g=1.5,"
    "deesser=i=0.3,acompressor=threshold=-20dB:ratio=2.5:attack=8:release=120"
)


def _ff(src: Path, out: Path, chain: str) -> Path:
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-af", chain,
                    "-ar", "48000", "-ac", "1", str(out)], check=True)
    return out


def clean_reference(src: Path, out: Path) -> Path:
    return _ff(src, out, "pan=mono|c0=c0," + STUDIO_CHAIN)


def polish(src: Path, out: Path) -> Path:
    return _ff(src, out, POLISH_CHAIN)


if __name__ == "__main__":   # python -m pipeline.voicefx raw.m4a assets/voice/reference.wav
    import sys
    clean_reference(Path(sys.argv[1]), Path(sys.argv[2]))
