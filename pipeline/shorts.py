"""Two Shorts per episode, cut from the finished long video at its two highest-tension moments.

Each Short (P5):
  - is 40-50 s including the spoken call to action,
  - ends right on a cliffhanger peak, before the climax's payoff,
  - ends with a spoken CTA in the narrator's voice pointing to the Related Video link
    (worded differently for every Short), plus an on-screen card,
  - is reframed to 9:16 with burned captions and the AI disclosure label.
The 'Related video' link itself can't be set through the public API, so it's a Studio step in
the review issue.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from . import config

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
CTA_SECONDS = 4.0   # planning allowance; real CTA length comes from the voice file


def windows(script: dict) -> list[dict]:
    """Two non-overlapping windows that END on the two highest-tension beats before the climax."""
    from .script import iter_beats

    cfg = config.channel()["shorts"]
    beats = [b for _, _, b in iter_beats(script)]
    climax_i = next((i for i, b in enumerate(beats) if b.get("climax")), len(beats))
    pool = [(int(b.get("tension", 0) or 0), i) for i, b in enumerate(beats[:climax_i]) if beats[i]["start"] > 20]
    if not pool:
        raise ValueError("no beats before the climax to cut Shorts from")
    out: list[dict] = []
    for _, peak in sorted(pool, reverse=True):
        end = beats[peak]["start"] + beats[peak]["dur"] - 0.2
        target = cfg["target_seconds"] - CTA_SECONDS
        start_i = peak
        while start_i > 0 and end - beats[start_i - 1]["start"] <= target + 2:
            start_i -= 1
        start = beats[start_i]["start"]
        if end - start + CTA_SECONDS < cfg["min_seconds"]:
            continue
        if any(not (end < w["start"] - 5 or start > w["end"] + 5) for w in out):
            continue
        out.append({"start": round(start, 2), "end": round(end, 2), "peak": beats[peak]["id"],
                    "total": round(end - start + CTA_SECONDS, 1)})
        if len(out) == cfg["per_long_video"]:
            break
    return sorted(out, key=lambda w: w["start"])


def _esc(t: str) -> str:
    return t.replace("\\", "\\\\").replace(":", "\\:").replace("'", "’").replace("%", "\\%").replace(",", "\\,")


def make_short(script: dict, long_video: Path, out: Path, win: dict, cta_audio: Path, cta_text: str) -> dict:
    from .script import iter_beats
    from .tts import duration

    s, e = win["start"], win["end"]
    dur = e - s
    card = max(2.5, duration(cta_audio) + 0.4)
    draws = []
    for _, _, b in iter_beats(script):
        bs, be = b["start"] + 0.15 - s, b["start"] + 0.15 + b.get("tts_dur", b["dur"]) - s
        if be <= 0 or bs >= dur:
            continue
        words = b["narration"].split()
        lines = [" ".join(words[i:i + 5]) for i in range(0, len(words), 5)][:3]
        for li, line in enumerate(lines):
            draws.append(
                f"drawtext=fontfile={FONT}:text='{_esc(line)}':fontsize=64:fontcolor=white:borderw=6:"
                f"bordercolor=black:x=(w-text_w)/2:y=1340+{li}*80:enable='between(t,{max(0, bs):.2f},{min(dur, be):.2f})'")
    label = _esc(config.channel()["policy"]["onscreen_label"])
    draws.append(f"drawtext=fontfile={FONT}:text='{label}':fontsize=34:fontcolor=white:box=1:boxcolor=black@0.5:"
                 f"boxborderw=10:x=(w-text_w)/2:y=1700")
    series = _esc(f"{script['series_title']} - Ep. {script['episode_number']}")
    draws.append(f"drawtext=fontfile={FONT}:text='{series}':fontsize=44:fontcolor=white:borderw=4:bordercolor=black:"
                 f"x=(w-text_w)/2:y=230")
    words = cta_text.split()
    for li, line in enumerate([" ".join(words[i:i + 4]) for i in range(0, len(words), 4)][:4]):
        draws.append(f"drawtext=fontfile={FONT}:text='{_esc(line.upper())}':fontsize=76:fontcolor=0xFFDD00:borderw=8:"
                     f"bordercolor=black:x=(w-text_w)/2:y=720+{li}*100:enable='gte(t,{dur:.2f})'")
    vf = (
        "[0:v]split[a][b];"
        "[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=30:2,eq=brightness=-0.12[bg];"
        "[b]scale=1600:-2,crop=1080:ih[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2-80,"
        f"tpad=stop_mode=clone:stop_duration={card:.2f}," + ",".join(draws) + "[v]"
    )
    af = (f"[0:a]afade=t=out:st={dur - 0.6:.2f}:d=0.6,apad=pad_dur={card:.2f}[main];"
          f"[1:a]aresample=48000,adelay={int(dur * 1000)}|{int(dur * 1000)},volume=1.6[cta];"
          f"[main][cta]amix=inputs=2:normalize=0,loudnorm=I=-14:TP=-1.5[a]")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(s), "-t", str(dur), "-i", str(long_video),
                    "-i", str(cta_audio), "-filter_complex", vf + ";" + af, "-map", "[v]", "-map", "[a]", "-r", "30",
                    "-t", f"{dur + card:.2f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)], check=True)
    return {"file": str(out), "source_start": s, "source_end": e, "duration": round(dur + card, 2), "cta": cta_text}


def make_all(script: dict, long_video: Path, outdir: Path, synth) -> list[dict]:
    """synth(text, path) -> path: the narrator voice used for the CTA."""
    res = []
    for i, (win, cta) in enumerate(zip(windows(script), script.get("short_ctas", []))):
        cta_wav = synth(cta, outdir / f"short_{i + 1}_cta.wav")
        res.append(make_short(script, long_video, outdir / f"short_{i + 1}.mp4", win, cta_wav, cta))
    smin, smax = config.channel()["shorts"]["min_seconds"], config.channel()["shorts"]["max_seconds"]
    for r in res:
        r["passed"] = smin - 1 <= r["duration"] <= smax + 1
    return res
