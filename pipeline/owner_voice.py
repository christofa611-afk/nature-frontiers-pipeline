"""Splits the owner's own recordings into per-beat clips.

Record from script.md (in the review release) in one file or one file per chapter, in order, and
drop the files in voice/inbox/<episode_id>/. faster-whisper (MIT, CPU) transcribes them with word
timestamps; words are matched to beats in order, and each beat is cut at the silence before its
first word. Ad-libs and retakes are fine: the aligner follows the script by fuzzy word matching,
and if more than 15% of a beat's words can't be found, produce stops and lists those beats.
"""
from __future__ import annotations

import difflib
import re
import subprocess
from pathlib import Path


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def transcribe(files: list[Path]) -> list[dict]:
    from faster_whisper import WhisperModel

    model = WhisperModel("small.en", device="cpu", compute_type="int8")
    out, offset = [], 0.0
    joined = []
    for f in files:
        segs, info = model.transcribe(str(f), word_timestamps=True, vad_filter=True)
        for s in segs:
            for w in s.words:
                out.append({"w": _words(w.word)[0] if _words(w.word) else "", "start": w.start + offset,
                            "end": w.end + offset, "file": len(joined)})
        joined.append(f)
        offset += float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                                 "-of", "csv=p=0", str(f)]).strip())
    return out, joined


def split_recordings(beats: list[dict], files: list[Path], outdir: Path, key: str = "narration") -> dict[str, Path]:
    outdir.mkdir(parents=True, exist_ok=True)
    spoken, _ = transcribe(files)
    concat = outdir / "_owner_full.wav"
    lst = outdir / "_owner_list.txt"
    lst.write_text("".join(f"file '{Path(f).resolve()}'\n" for f in files))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-ar", "48000", "-ac", "1", str(concat)], check=True)

    script_words = []
    for b in beats:
        script_words += [(b["id"], w) for w in _words(b[key])]
    sm = difflib.SequenceMatcher(a=[w for _, w in script_words], b=[s["w"] for s in spoken], autojunk=False)
    match = {}
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            match[blk.a + k] = blk.b + k

    paths, problems = {}, []
    idx = 0
    bounds = []
    for b in beats:
        n = len(_words(b[key]))
        found = [match[i] for i in range(idx, idx + n) if i in match]
        if n and len(found) / n < 0.85:
            problems.append(b["id"])
        bounds.append((b["id"], spoken[min(found)]["start"] if found else None, spoken[max(found)]["end"] if found else None))
        idx += n
    if problems:
        raise RuntimeError(f"recording doesn't match the script for beats {problems[:10]}; re-record those lines")
    for bid, s, e in bounds:
        p = outdir / f"{bid}.wav"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{max(0, s - 0.08):.3f}", "-to", f"{e + 0.12:.3f}",
                        "-i", str(concat), "-af",
                        "highpass=f=70,acompressor=threshold=-20dB:ratio=2.5:attack=8:release=120,"
                        "afade=t=in:d=0.03,areverse,afade=t=in:d=0.05,areverse", "-ar", "48000", "-ac", "1", str(p)],
                       check=True)
        paths[bid] = p
    return paths
