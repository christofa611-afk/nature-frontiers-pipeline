"""Quality and policy gates. A failed gate blocks the episode; it never reaches the review issue.

Every owner rule that can be measured is checked here (rule numbers refer to docs/RULES.md):
 N2  AI disclosure flag/label/description          N3  no recycled phrasing or look-alike openings
 N4  fact-check pass, sourced facts, real matchup   N5  gore lexicon in visuals, titles, thumbnails
 N6  varied sentence length + breathing pauses      N7  shot length (checked in visuals gate)
 N8  no intro/fluff, stakes inside 5 s              N9  titles/thumbnails only promise what's in script
 N10 description: no tag lists, max 3 hashtags      P1  3 titles < 55 chars, 0-2 word thumbnail text
 P2  question + stakes before 15 s                  P3  5 chapters, twist at end of each
 P5  two 40-50 s Shorts before the climax           P6  20 s bridge to a companion episode
 Y1-Y8 YouTube AI & automation safety guidelines (docs/YOUTUBE_POLICY.md): YMYL/fake-news, likeness and
       profanity lexicons, runtime variety, plus the disclosure and review gates above
"""
from __future__ import annotations

import json
import math
import re
import statistics
from collections import Counter

from . import config

BANNED_PHRASES = [
    "in this video", "in today's video", "hey guys", "smash that like", "don't forget to subscribe",
    "welcome back", "welcome to the channel", "without further ado", "let's dive in", "buckle up",
    "sub for sub", "sub4sub", "comment below", "let me know in the comments", "before we begin",
    "long ago", "throughout history", "since ancient times", "millions of years ago",
]
STAKES_WORDS = re.compile(
    r"\b(die|dies|death|kill|kills|survive|survives|survival|lose|loses|only one|last|starve|drown|alive|"
    r"risk|wins?|decides?|chance|odds|seconds?|hunt|hunts|strike|jaws|venom|trap)\b", re.I)


def _contains_gore(text: str) -> list[str]:
    low = text.lower()
    return [w for w in config.gore_lexicon() if re.search(rf"\b{re.escape(w)}\b", low)]


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


def check_script(script: dict) -> dict:
    from .script import estimate_timings, iter_beats

    cfg = config.channel()["long_form"]
    script = estimate_timings(script)
    errors, warnings = [], []
    beats = [b for _, _, b in iter_beats(script)]
    narration = " ".join(b["narration"] for b in beats)

    # Runtime
    lo, hi = (m * 60 for m in cfg["target_minutes"])
    rt = script["runtime_seconds"]
    if not lo <= rt <= hi:
        need = int((lo - rt) / 60 * cfg["words_per_minute"]) if rt < lo else -int((rt - hi) / 60 * cfg["words_per_minute"])
        errors.append(f"runtime {rt/60:.1f} min is outside {lo/60:.0f}-{hi/60:.0f} min "
                      f"({'add' if need > 0 else 'cut'} about {abs(need)} words)")

    # N8 / P2: hook
    cold = script["chapters"][0]
    if not cold.get("cold_open"):
        errors.append("first chapter must be the cold open")
    else:
        cold_end = cold["beats"][-1]["start"] + cold["beats"][-1]["dur"]
        q = next((b for b in cold["beats"] if "?" in b["narration"]), None)
        if q is not None and q["start"] >= cfg["hook_seconds"]:   # P2: question asked before 0:15
            errors.append(f"central question starts at {q['start']:.1f}s; must start before {cfg['hook_seconds']}s (P2)")
        if cold_end > cfg["hook_seconds"] + 5:
            errors.append(f"cold open runs {cold_end:.1f}s; keep it near {cfg['hook_seconds']}s (P2)")
        first5 = " ".join(b["narration"] for b in cold["beats"] if b["start"] < cfg["stakes_within_first_seconds"])
        if not STAKES_WORDS.search(first5):
            errors.append(f"no survival stakes in the first {cfg['stakes_within_first_seconds']}s (N8)")
        if not any("?" in b["narration"] for b in cold["beats"]):
            errors.append("the cold open must ask the episode's central question before 0:15 (P2)")
        if len({b.get("shot") for b in cold["beats"]}) < 3:
            errors.append("cold open needs at least 3 different shot types")
    for p in BANNED_PHRASES:
        if p in narration.lower():
            errors.append(f"banned intro/filler/engagement phrase '{p}' (N8/N12)")

    # P3: exactly 5 chapters, each ends on a twist
    body = [c for c in script["chapters"] if not c.get("cold_open")]
    lo_c, hi_c = cfg["chapters"]
    if not lo_c <= len(body) <= hi_c:
        errors.append(f"{len(body)} chapters; need {lo_c}-{hi_c} (P3)")
    for c in body[:-1]:
        if not c["beats"] or not c["beats"][-1].get("open_loop"):
            errors.append(f"chapter '{c['title']}' does not end on a twist/open loop (P3)")
    loops = [b["start"] for b in beats if b.get("open_loop")]
    points = [0.0] + loops + [rt]
    for a, b in zip(points, points[1:]):
        if b - a > cfg["open_loop_every_seconds"][1] + 20:
            errors.append(f"no open loop between {a/60:.1f} and {b/60:.1f} min")
            break

    # N6: delivery
    lens = [len(s.split()) for s in _sentences(narration)]
    if len(lens) > 10 and statistics.pstdev(lens) < cfg["min_sentence_len_stdev"]:
        errors.append(f"sentence lengths are too uniform (stdev {statistics.pstdev(lens):.1f}); vary rhythm (N6)")
    paused = sum(1 for b in beats if float(b.get("pause_after", 0) or 0) >= 0.4)
    if beats and paused / len(beats) < cfg["min_pause_cue_ratio"]:
        errors.append(f"only {paused}/{len(beats)} beats have breathing pauses (N6)")
    if beats and sum(1 for b in beats if b.get("delivery")) / len(beats) < 0.9:
        errors.append("delivery cues missing on beats (N6)")
    walls = [b["id"] for b in beats if len(b["narration"].split()) > 55]
    if walls:
        errors.append(f"beats {walls[:3]} are walls of text (>55 words) (N6)")

    # Climax and the two Shorts (P5)
    climax = [b for b in beats if b.get("climax")]
    if not climax:
        errors.append("no beat marked as climax")
    else:
        from .shorts import windows
        try:
            wins = windows(script)
            smin, smax = config.channel()["shorts"]["min_seconds"], config.channel()["shorts"]["max_seconds"]
            for w in wins:
                if not smin <= w["total"] <= smax:
                    errors.append(f"Short window {w['start']:.0f}s is {w['total']:.0f}s; need {smin}-{smax}s (P5)")
                if w["end"] > climax[0]["start"]:
                    errors.append("a Short window reaches into the climax (P5)")
            if len(wins) < config.channel()["shorts"]["per_long_video"]:
                errors.append("could not find two separate high-tension moments for Shorts (P5)")
        except ValueError as exc:
            errors.append(f"Shorts: {exc}")
    if len({c.strip().lower() for c in script.get("short_ctas", [])}) < 2:
        errors.append("need 2 different spoken Short CTAs (P5)")

    # P6: bridge
    tease = script.get("end_tease", {}).get("narration", "")
    if "?" not in tease and "next" not in tease.lower() and "watch" not in tease.lower():
        errors.append("final bridge must lead into a companion episode (P6)")
    if len(tease.split()) < 25:
        errors.append("final bridge is shorter than ~20 seconds (P6)")

    # N5: gore
    for b in beats:
        hits = _contains_gore(b.get("visual", ""))
        if hits:
            errors.append(f"{b['id']} visual prompt contains banned terms {hits} (N5)")
    for c in script.get("thumbnail_concepts", []):
        if _contains_gore(json.dumps(c)):
            errors.append("a thumbnail concept contains banned terms (N5)")

    # P1 / N9 / N10: titles and thumbnails
    tcfg = config.channel()["titles"]
    titles = script.get("titles", [])
    if len(titles) != tcfg["count"]:
        errors.append(f"need exactly {tcfg['count']} titles, got {len(titles)} (P1)")
    for t in titles:
        if len(t) > tcfg["max_chars"]:
            errors.append(f"title '{t}' is {len(t)} chars; max {tcfg['max_chars']} (P1)")
        if _contains_gore(t):
            errors.append(f"title '{t}' contains banned terms (N5)")
        if t.count(",") >= 3 or t.count("|") >= 2 or len(re.findall(r"#\w+", t)):
            errors.append(f"title '{t}' looks keyword-stuffed (N10)")
        errors += [f"title '{t}' names '{w}' which never appears in the script (N9)"
                   for w in _promised_animals(t, script) if w.lower() not in narration.lower()]
    for i, a in enumerate(titles):
        for b in titles[:i]:
            if _jaccard(a, b) > 0.5:
                errors.append(f"titles '{a}' and '{b}' are not distinct (P1)")
    concepts = script.get("thumbnail_concepts", [])
    if len(concepts) != 3:
        errors.append("need exactly 3 thumbnail briefs (P1)")
    for c in concepts:
        if len((c.get("text") or "").split()) > config.channel()["thumbnails"]["max_words"]:
            errors.append(f"thumbnail text '{c['text']}' is over {config.channel()['thumbnails']['max_words']} words (P1)")
        for key in ("predator", "threat"):
            animal = (c.get(key) or "").split()[-1:] if c.get(key) else []
            if animal and animal[0].lower().rstrip("s") not in narration.lower():
                errors.append(f"thumbnail shows '{c.get(key)}' which is not in the script (N9)")
        txt = (c.get("text") or "").lower()
        if txt and any(txt in t.lower() for t in titles):
            errors.append(f"thumbnail text '{c['text']}' repeats the title instead of completing it (P1)")

    # N4: facts
    facts = [f for f in script.get("facts", []) if f.get("source")]
    if len(facts) < 5:
        errors.append(f"only {len(facts)} sourced facts; need at least 5 (N4)")
    no_url = [f["claim"][:40] for f in facts if not re.match(r"https?://", f.get("url") or "")]
    if no_url:
        errors.append(f"{len(no_url)} facts have no source URL/DOI (N4)")
    fc = script.get("factcheck")
    if fc is None:
        errors.append("fact-check pass did not run (N4)")
    else:
        if fc.get("matchup_real") is False:
            errors.append(f"species matchup is not real: {fc.get('matchup_note')} (N4)")
        bad = [i for i in fc.get("issues", []) if i.get("verdict") in ("false", "uncertain")]
        for i in bad[:8]:
            errors.append(f"{i.get('beat')}: {i.get('verdict')} claim '{i.get('claim')}' -> {i.get('fix')} (N4)")

    # N2: disclosure always on
    pol = config.channel()["policy"]
    if not pol.get("altered_or_synthetic"):
        errors.append("policy.altered_or_synthetic must be true: every video discloses AI generation (N2)")
    if "AI" not in pol.get("disclosure_line", "") or not pol.get("onscreen_label"):
        errors.append("disclosure line / on-screen label missing (N2)")

    # N3: originality vs every earlier script (+ EP.6 reference lines)
    dist, nearest = originality(script)
    if dist < config.channel()["policy"]["min_originality_distance"]:
        errors.append(f"too similar to {nearest} (distance {dist:.2f}) (N3)")
    shared, opening_clash = template_overlap(script)
    if len(shared) > cfg["max_shared_6grams_with_past"]:
        errors.append(f"recycled phrasing from past scripts: {shared[:3]} (N3)")
    if opening_clash:
        errors.append(f"opening line is too close to a past opening: '{opening_clash}' (N3)")
    lines = Counter(b["narration"].strip().lower() for b in beats)
    dupes = [l for l, n in lines.items() if n > 1 and len(l) > 25]
    if dupes:
        errors.append(f"repeated narration lines inside the script: {dupes[:2]} (N3)")

    # Y-rules: YouTube AI & automation safety guidelines (docs/YOUTUBE_POLICY.md)
    meta_text = " ".join([*map(str, script.get("titles", [])), *map(str, script.get("thumbnail_concepts", []))])
    for sec, code in (("ymyl", "Y4"), ("likeness", "Y5"), ("profanity", "Y7")):
        hits = policy_hits(script_text(script) + " " + meta_text, sec)
        if hits:
            errors.append(f"policy terms ({sec}) in script/titles: {hits[:4]} ({code})")
    same = [p for p in _past_runtimes() if rt and abs(p - rt) < 10]
    if same:
        warnings.append(f"runtime {rt:.0f}s is within 10 s of a recent episode: vary lengths (Y2)")

    return {"passed": not errors, "errors": errors, "warnings": warnings,
            "runtime_seconds": rt, "originality_distance": round(dist, 3), "nearest": nearest}


ANIMALS = re.compile(
    r"\b(lion(?:ess)?|crocodile|croc|hippo|hyena|leopard|cheetah|tiger|bear|wolf|wolves|lynx|fox|badger|mamba|cobra|"
    r"python|adder|viper|mongoose|komodo|dragon|dhole|jaguar|anaconda|orca|shark|eagle|buffalo|elephant|rhino|"
    r"wolverine|ibex|snake|gorilla|baboon|zebra|wildebeest|gazelle|impala|bison|deer|moose|salmon)s?\b", re.I)


def _promised_animals(text: str, script: dict) -> list[str]:
    return [m.group(1) for m in ANIMALS.finditer(text)]


def _jaccard(a: str, b: str) -> float:
    wa, wb = set(re.findall(r"[a-z]+", a.lower())), set(re.findall(r"[a-z]+", b.lower()))
    return len(wa & wb) / len(wa | wb) if wa | wb else 0.0


# --- originality ---------------------------------------------------------------------------

REFERENCE_LINES = [   # signature lines of the published EP.6 - never reuse verbatim
    "Two banks. One lioness. Only one kills.",
    "Safe bank. Safe drink. Case closed. Except it isn't.",
    "Ambush predators don't really hunt animals. They hunt places.",
    "The bank is the weapon. The crocodile is where it points.",
]


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z']{2,}", text.lower())


def _ngrams(text: str, n: int = 3) -> Counter:
    t = _tokens(text)
    return Counter(" ".join(t[i:i + n]) for i in range(len(t) - n + 1))


def _cos(a: Counter, b: Counter) -> float:
    common = set(a) & set(b)
    num = sum(a[k] * b[k] for k in common)
    den = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return num / den if den else 0.0


def script_text(script: dict) -> str:
    return " ".join(b["narration"] for c in script["chapters"] for b in c["beats"]) + " " + \
        script.get("end_tease", {}).get("narration", "")


def _past(script: dict):
    from .planner import produced_episodes
    return [o for o in produced_episodes() if o.get("episode_id") != script.get("episode_id")]


def originality(script: dict) -> tuple[float, str | None]:
    """1 - max trigram cosine similarity against every stored script."""
    mine = _ngrams(script_text(script))
    best, nearest = 0.0, None
    for other in _past(script):
        sim = _cos(mine, _ngrams(script_text(other)))
        if sim > best:
            best, nearest = sim, other.get("episode_id")
    return 1.0 - best, nearest


def template_overlap(script: dict) -> tuple[list[str], str | None]:
    """Shared 6-word sequences with any past script or the EP.6 reference lines, and opening clashes."""
    mine = set(_ngrams(script_text(script), 6))
    shared: set[str] = set()
    past_texts = [script_text(o) for o in _past(script)] + REFERENCE_LINES
    for t in past_texts:
        shared |= mine & set(_ngrams(t, 6))
    opening = script["chapters"][0]["beats"][0]["narration"] if script["chapters"][0]["beats"] else ""
    openings = [o["chapters"][0]["beats"][0]["narration"] for o in _past(script) if o.get("chapters")] + REFERENCE_LINES[:1]
    clash = next((o for o in openings if _jaccard(o, opening) >= 0.5), None)
    for line in REFERENCE_LINES:
        if line.lower() in script_text(script).lower():
            shared.add(line)
    return sorted(shared), clash


# --- visuals / render-level checks ----------------------------------------------------------

def policy_hits(text: str, section: str) -> list[str]:
    low = text.lower()
    return [w for w in config.policy_lexicon().get(section, []) if re.search(rf"\b{re.escape(w)}\b", low)]


def _past_runtimes(limit: int = 4) -> list[float]:
    out = []
    for p in sorted((config.STATE_DIR / "episodes").glob("*/metadata.json"))[-limit:]:
        try:
            out.append(float(json.loads(p.read_text())["summary"]["runtime_seconds"]))
        except Exception:  # noqa: BLE001
            pass
    return out


def check_shots(shots: list[dict]) -> list[str]:
    """N7: no shot longer than max_shot_seconds; N5: no gore in any prompt."""
    mx = config.channel()["long_form"]["max_shot_seconds"]
    errs = [f"shot {s['id']} is {s['dur']:.1f}s (max {mx}s) (N7)" for s in shots
            if s["dur"] > mx + 0.05 and s.get("beat") != "tease"]
    from .visuals import LOOK   # LOOK itself says "no blood": check only the shot-specific part
    errs += [f"shot {s['id']} prompt has banned terms {_contains_gore(s['prompt'].replace(LOOK, ''))} (N5)"
             for s in shots if _contains_gore(s["prompt"].replace(LOOK, ""))]
    errs += [f"shot {s['id']} prompt depicts a real/identifiable person {policy_hits(s['prompt'], 'likeness')} (Y5)"
             for s in shots if policy_hits(s["prompt"], "likeness")]
    return errs


def check_description(desc: str, primary_terms: list[str]) -> list[str]:
    """N10 / P7: natural prose, front-loaded terms, no tag dumps, max 3 hashtags."""
    errs = [f"description has policy terms ({sec}) {policy_hits(desc, sec)[:3]} (Y4/Y5/Y7)"
            for sec in ("ymyl", "likeness", "profanity") if policy_hits(desc, sec)]
    head = " ".join(desc.splitlines()[:4]).lower()   # line 1-2 after the AI disclosure line + blank
    if primary_terms and not any(t.lower() in head for t in primary_terms):
        errs.append("description does not front-load the main search terms in its first lines (P7)")
    for line in desc.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 5 and sum(len(p.split()) <= 3 for p in parts) >= 5:
            errs.append(f"comma-separated keyword list in description: '{line[:60]}...' (N10)")
    if len(re.findall(r"#\w+", desc)) > 3:
        errs.append("more than 3 hashtags in description (N10)")
    words = re.findall(r"[a-z]+", desc.lower())
    common = Counter(w for w in words if len(w) > 4).most_common(1)
    if common and words and common[0][1] / len(words) > 0.06:
        errs.append(f"word '{common[0][0]}' is repeated too often in the description (N10)")
    return errs


def check_video_only(shots: list[dict]) -> list[str]:
    """Owner rule (Dec 17 2026): strictly video footage. Any still, stock photo or placeholder blocks the episode."""
    if not config.channel()["policy"].get("video_only"):
        return []
    bad = [s["id"] for s in shots if s.get("beat") != "thumb" and
           (s.get("missing") or not str(s.get("file", "")).lower().endswith((".mp4", ".mov", ".webm")))]
    return [f"{len(bad)} shots are not video footage (video-only rule): {bad[:8]}"] if bad else []


def check_image_to_video(shots: list[dict]) -> list[str]:
    """Owner rule (Dec 17 2026): every scene is a clean AI still turned into video by an image-to-video model."""
    if not config.channel()["policy"].get("image_to_video"):
        return []
    bad = [s["id"] for s in shots if s.get("beat") != "thumb" and s.get("file") and not s.get("missing")
           and "I2V" not in str(s.get("model", ""))]
    return [f"{len(bad)} clips were not made image-to-video: {bad[:8]}"] if bad else []


def check_photoreal(shots: list[dict]) -> list[str]:
    """Owner rule (Dec 17 2026): photoreal only, no cartoon/CGI look, and the animal the narration names must be
    on screen. The GPU worker scores each clip with CLIP and retries on new seeds; any clip that still fails
    blocks the episode."""
    bad = [f"{s['id']} (photoreal {s['qc']['photoreal']}, subject {s['qc']['subject']})"
           for s in shots if s.get("qc") and not s["qc"].get("pass")]
    return [f"{len(bad)} clips failed the photoreal/subject check: {bad[:6]}"] if bad else []


def check_render(video_path, expected_seconds: float, licenses: list[dict]) -> dict:
    """Checks the finished file: duration, loudness, and that every asset has a usable licence (N1)."""
    import subprocess

    errors = []
    dur = float(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video_path)]).strip())
    if abs(dur - expected_seconds) > 5:
        errors.append(f"rendered duration {dur:.1f}s differs from plan {expected_seconds:.1f}s")
    out = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video_path), "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    m = re.findall(r"I:\s+(-?\d+\.\d) LUFS", out)
    lufs = float(m[-1]) if m else None
    if lufs is not None and not -16.5 <= lufs <= -12.5:
        errors.append(f"integrated loudness {lufs} LUFS, expected about -14")
    allowed = {"CC0", "PD", "generated", "own", "Pexels"}
    for lic in licenses:
        if lic.get("license") not in allowed:
            errors.append(f"asset {lic.get('file')} has unapproved licence {lic.get('license')} (N1)")
    return {"passed": not errors, "errors": errors, "duration": dur, "lufs": lufs}
