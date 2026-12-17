"""Edits the episode: shot clips -> one graded timeline -> mux with the mixed audio.

Stills get slow camera moves (push in / pull out / pans); AI clips are scaled, retimed to the
shot length and graded the same way. A light, shared grade and film grain make AI, stock
and stills read as one film and soften AI artefacts.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from . import config

from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1920, 1080, 30
GRADE = "eq=contrast=1.06:saturation=1.08:gamma=0.98,noise=alls=3:allf=t,format=yuv420p"
ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-maxrate", "10M", "-bufsize", "20M"]
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def _run(cmd: list[str]):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def _move_expr(move: str, frames: int) -> tuple[str, str, str]:
    # zoompan expressions on a 1.25x pre-scaled image
    if move == "push_in":
        return f"1+0.15*on/{frames}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if move == "pull_out":
        return f"1.15-0.15*on/{frames}", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if move == "pan_left":
        return "1.12", f"(iw-iw/zoom)*(1-on/{frames})", "ih/2-(ih/zoom/2)"
    if move == "pan_right":
        return "1.12", f"(iw-iw/zoom)*on/{frames}", "ih/2-(ih/zoom/2)"
    return "1.12", "iw/2-(iw/zoom/2)", f"(ih-ih/zoom)*(1-on/{frames})"   # tilt_up


def _diagram(src: Path, text: str, dest: Path) -> Path:
    img = Image.open(src).convert("RGB").resize((W, H))
    d = ImageDraw.Draw(img, "RGBA")
    font = ImageFont.truetype(FONT, 58)
    words = text.split()
    label = " ".join(words[:8])
    tw = d.textlength(label, font=font)
    d.rounded_rectangle([(W - tw) / 2 - 30, H - 210, (W + tw) / 2 + 30, H - 110], 18, fill=(0, 0, 0, 160))
    d.text(((W - tw) / 2, H - 200), label, font=font, fill=(255, 214, 80))
    img.save(dest)
    return dest


def render_shot(shot: dict, outdir: Path, beat_text: str = "", label_filter: str = "") -> Path:
    out = outdir / f"{shot['id']}.mp4"
    if out.exists():
        return out
    dur = max(0.5, shot["dur"])
    frames = int(round(dur * FPS))
    src = Path(shot["file"])
    if src.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
        if shot.get("diagram"):
            src = _diagram(src, beat_text, outdir / f"{shot['id']}_diagram.png")
        z, x, y = _move_expr(shot.get("move", "push_in"), frames)
        vf = (f"scale={int(W * 1.25)}:{int(H * 1.25)}:force_original_aspect_ratio=increase,"
              f"crop={int(W * 1.25)}:{int(H * 1.25)},"
              f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={W}x{H}:fps={FPS},{GRADE}{label_filter}")
        _run(["ffmpeg", "-y", "-loop", "1", "-i", str(src), "-vf", vf, "-frames:v", str(frames), *ENC, "-an", str(out)])
    else:
        src_dur = float(subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(src)]).strip() or dur)
        # Owner rule (Dec 17 2026): natural pace. Never slow down or speed up a clip (setpts stays 1.0).
        # 16 -> 30 fps by motion interpolation (adds in-between frames, same real-time speed); a clip longer
        # than the shot is trimmed; a clip up to 0.25 s short holds its last frame (clips are made >= shot length).
        short = dur - src_dur
        if short > 0.25 and config.channel()["long_form"].get("natural_speed", True):
            raise ValueError(f"{shot['id']}: clip {src_dur:.2f}s is shorter than its {dur:.2f}s shot; "
                             "it would need slow motion (natural-speed rule)")
        vf = (f"minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:vsbmc=1,"
              f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,"
              f"crop={W}:{H},tpad=stop_mode=clone:stop_duration=0.3,{GRADE}{label_filter}")
        _run(["ffmpeg", "-y", "-i", str(src), "-vf", vf, "-frames:v", str(frames), *ENC, "-an", str(out)])
    return out


def render_timeline(script: dict, shots: list[dict], workdir: Path, label: str = "") -> Path:
    """label: on-screen AI disclosure, burned into every shot in the first 6 s and the end bridge."""
    from .script import iter_beats

    text = {b["id"]: b["narration"] for _, _, b in iter_beats(script)}
    clips_dir = workdir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)
    tease_start = script["end_tease"]["start"]
    parts = []
    for s in shots:
        lf = ""
        if label and s["start"] < 6:
            lf = "," + disclosure_filter(label, None).replace("lt(t,6)", f"lt(t,{6 - s['start']:.2f})")
        elif label and s["start"] >= tease_start - 0.01:
            lf = "," + disclosure_filter(label, None).replace("enable='lt(t,6)'", "enable='1'")
        parts.append(render_shot(s, clips_dir, text.get(s["beat"], ""), lf))
    lst = workdir / "concat.txt"
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
    video = workdir / "timeline.mp4"
    _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(video)])
    return video


def disclosure_filter(label: str, tease_start: float | None) -> str:
    """On-screen AI disclosure: first 6 s, and again from the end tease to the end."""
    txt = label.replace(":", "\\:").replace("'", "\u2019")
    when = "lt(t,6)" + (f"+gte(t,{tease_start:.2f})" if tease_start else "")
    return (f"drawtext=fontfile={FONT}:text='{txt}':fontsize=30:fontcolor=white@0.92:box=1:"
            f"boxcolor=black@0.45:boxborderw=12:x=40:y=40:enable='{when}'")


def mux(video: Path, audio: Path, out: Path) -> Path:
    _run(["ffmpeg", "-y", "-i", str(video), "-i", str(audio), "-map", "0:v", "-map", "1:a",
          "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-shortest", "-movflags", "+faststart", str(out)])
    return out


def _ts(t: float, srt: bool = True) -> str:
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    if srt:
        return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int((s % 1) * 1000):03d}"
    return f"{int(m)}:{int(s):02d}" if h == 0 else f"{int(h)}:{int(m):02d}:{int(s):02d}"


def captions(script: dict, out: Path, key: str = "narration") -> Path:
    from .script import iter_beats

    rows = []
    items = [b for _, _, b in iter_beats(script)] + [script["end_tease"]]
    for i, b in enumerate(items, 1):
        start = b["start"] + 0.15
        end = start + b.get("tts_dur", b["dur"])
        rows.append(f"{i}\n{_ts(start)} --> {_ts(end)}\n{b[key]}\n")
    out.write_text("\n".join(rows))
    return out


def chapters(script: dict) -> list[tuple[str, str]]:
    """YouTube chapters: first at 0:00, at least 3, each at least 10 s. Cold open merges into chapter 1."""
    out = []
    for ch in script["chapters"]:
        if ch.get("cold_open"):
            continue
        t = 0.0 if not out else ch["beats"][0]["start"]
        out.append((_ts(t, srt=False), ch["title"]))
    return out
