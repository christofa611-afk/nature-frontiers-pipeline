"""Writes an episode script in the channel's style, fact-checks it, then loops until every gate passes.

Each episode is written from its own outline (characters, decision, framework, false resolution,
climax, thesis, bridge), and the writer is shown the openings and signature lines of all past
episodes so it can't recycle them. That is what YouTube's inauthentic-content policy looks for.
"""
from __future__ import annotations

import json

from . import config, llm, quality

SYSTEM = """You are the head writer of the wildlife documentary channel Nature Frontiers.
You write original, factually careful narration in the channel's house style (below).

NON-NEGOTIABLE RULES
- Every behaviour, number, range and species interaction must be real and documented. Never invent
  traits, habitats, records or matchups between species whose ranges don't overlap in the wild.
  If unsure, leave it out. Dramatised scenes must match documented behaviour.
- No blood, wounds, gore, cruelty, prolonged suffering or staged fights in visual prompts or
  thumbnails. Predation is shown as approach, tension, the miss, the escape or the standoff.
- No channel intro, no "welcome back", no "in today's video", no slow background history at the
  start: open inside the tension.
- No recycled phrasing: never reuse the lines listed under PAST EPISODES.
- Titles and thumbnails only promise what happens in the script.

HOUSE STYLE
-----------
{style}
"""

OUTLINE_PROMPT = """Plan episode {episode_number} of the series "{series_title}".
Idea: {idea}
Species: {species}
Companion episodes in the same playlist (pick ONE for the final 20-second bridge): {companions}
{continuity}
Target runtime: {minutes} minutes at {wpm} words per minute (about {words} narration words).

PAST EPISODES (do not reuse these openings, catchphrases, framework names or theses):
{past}

Return JSON with keys:
  logline: one sentence
  question: the single question the episode answers (asked by 0:15, answered at the end)
  universal_theme: one of parental defense | territory war | venom vs armor | extreme weather survival | hunger and risk | rivalry
  range_check: one sentence explaining where these species genuinely overlap in the wild (or "single species")
  characters: list of {{name_or_role, species, age_or_size, distinctive_look}} (consistent visual identity)
  setting: {{place, season, time_of_day, why_danger_exists}}
  framework: {{name, rule_of_three: [three short tells], how_applied_twice}}
  false_resolution: the moment the danger seems over but isn't (new wording)
  climax: a near-miss, escape or standoff (no gore) and what physically decides it
  thesis: one new memorable line
  bridge: {{companion_episode, line}} the final ~20 seconds that leads into the companion episode
  chapters: exactly 5 {{title, summary, target_words, ending_twist}} (~2.5 min each; every chapter ends on
            a new biological twist, environmental hazard or rival)
  facts: at least 6 {{claim, source, url}} where source is a peer-reviewed paper (with DOI url), a
         university, or a recognised authority (IUCN, Smithsonian, national park service...) with a URL
  titles: exactly 3 distinct titles, each UNDER 55 characters, curiosity structures such as
          "Why [Predator] Never Attacks [Prey]" or "What Happens When [A] Enters [B]'s Territory"
  thumbnail_concepts: exactly 3 {{predator, predator_action, threat, threat_reaction, lighting, text (0-2 words, may be ""),
                      completes_title (which title index 0-2 it pairs with and how it completes the thought)}}
  short_ctas: 2 different spoken lines (under 14 words) that end a Short and point to the Related Video link below
"""

CHAPTER_PROMPT = """Write the beats for this part of the episode.

EPISODE OUTLINE:
{outline}

WRITE NOW: {part}
Length is a HARD requirement: write {beats} beats, each beat's narration {lo}-{hi} words, so the
part totals about {words} words (never fewer than {min_words}).
{extra}

Return JSON: a list of beats. Each beat is
  {{"narration": "1-3 sentences. Vary sentence length: mix 2-4 word punches with longer flowing lines.",
    "delivery": "hushed|tense|urgent|warm|matter-of-fact|awe",
    "pause_after": seconds of breathing room after the line (0, 0.4, 0.8 or 1.5; use 0.8+ after reveals),
    "visual": "a concrete shot for an image/video model: subject, action, lens, light. No gore, no blood.",
    "shot": "wide|medium|close|macro|aerial|underwater|slow-motion|habitat-map",
    "ambient": "river|savanna|forest|snow|reeds|night|wind|ocean|jungle|silence",
    "music": "calm|tension|pulse|silence|resolve",
    "sfx": ["0-2 of: splash, ripple, reeds, growl, roar, hiss, birds_takeoff, footsteps_mud, thunder, wind_gust, heartbeat, insects_stop, whoosh, low_hit"],
    "open_loop": true if this beat raises an unresolved question/new threat,
    "tension": 1-10,
    "climax": true only for the climax beat(s)}}
"""

FACTCHECK_PROMPT = """You are a strict wildlife fact-checker. For each numbered narration line below, list every
factual claim about biology, behaviour, numbers, ranges or species interactions and judge it.
Verdicts: "supported" (well documented), "uncertain" (plausible but not well documented),
"false" (contradicts the literature). Story actions of the dramatised characters are not claims
unless they describe what the species can or typically does.

Also judge the overall matchup: do these species meet in the wild? {species}

Return JSON {{"matchup_real": true/false, "matchup_note": "...",
  "issues": [{{"beat": "b012", "claim": "...", "verdict": "uncertain|false", "fix": "..."}}]}}
Only include uncertain or false claims in issues.

LINES:
{lines}
"""

REPAIR_PROMPT = """The draft below failed these checks:
{issues}

Fix ONLY what is needed to pass, keeping the voice. Return the full corrected JSON in the same shape:
{{"chapters": [{{"title", "cold_open"?, "beats": [...]}}], "end_tease": {{"narration", "pause_after"}},
  "titles": [3 strings], "thumbnail_concepts": [3 objects]}}

DRAFT:
{draft}
"""


def _sys() -> str:
    return SYSTEM.format(style=config.style_bible())


def past_summary(limit: int = 30) -> str:
    from .planner import produced_episodes

    lines = []
    for e in produced_episodes()[-limit:]:
        try:
            first = e["chapters"][0]["beats"][0]["narration"]
            o = e.get("outline", {})
            lines.append(f"- {e.get('episode_id')}: opening \"{first}\" | framework \"{o.get('framework', {}).get('name')}\" "
                         f"| thesis \"{o.get('thesis')}\" | false resolution \"{o.get('false_resolution')}\"")
        except (KeyError, IndexError):
            continue
    lines.append('- EP.6 (published): opening "Two banks. One lioness. Only one kills." | false resolution '
                 '"Safe bank. Safe drink. Case closed. Except it isn\'t." | thesis "Ambush predators don\'t really hunt '
                 'animals. They hunt places."')
    return "\n".join(lines)


def companions(plan: dict) -> list[str]:
    from .planner import produced_episodes

    same = [e.get("titles", [e["idea"]])[0] for e in produced_episodes() if e.get("series") == plan["series"]]
    upcoming = [b["idea"] for b in config.series()["backlog"] if b["series"] == plan["series"] and b["idea"] != plan["idea"]]
    return (same[-3:] + upcoming[:2]) or [plan["series_title"]]


def write_outline(plan: dict) -> dict:
    lf = config.channel()["long_form"]
    minutes = sum(lf["target_minutes"]) / 2
    continuity = (
        f"Continuity: the previous episode ended with: \"{plan['previous_cliffhanger']}\" Pay it off early."
        if plan.get("previous_cliffhanger") else "")
    return llm.complete_json(
        OUTLINE_PROMPT.format(
            episode_number=plan["episode_number"], series_title=plan["series_title"], idea=plan["idea"],
            species=", ".join(plan["species"]), companions="; ".join(companions(plan)), continuity=continuity,
            minutes=minutes, wpm=lf["words_per_minute"], words=int(minutes * lf["words_per_minute"]),
            past=past_summary()),
        system=_sys())


EXPAND_PROMPT = """This chapter is too short: {got} words, it needs {words}. Rewrite it as a longer chapter,
adding about {n} NEW beats (about {add} more words) of real story and well-documented science in the
middle, keeping the opening beat and the final twist beat exactly. Same JSON beat format as given.

EPISODE OUTLINE:
{outline}

CURRENT BEATS:
{beats}

Return JSON: the full list of beats for the chapter."""


def _words(beats) -> int:
    return sum(len(str(b.get("narration", "")).split()) for b in beats if isinstance(b, dict)) \
        if isinstance(beats, list) else 0


def _chapter_words(outline: dict) -> int:
    lf = config.channel()["long_form"]
    mid = sum(lf["target_minutes"]) / 2 * lf["words_per_minute"] * 0.9  # leave room for pauses
    return int((mid - lf["hook_seconds"] / 60 * lf["words_per_minute"]) / max(1, len(outline.get("chapters", [])) or 5))


def _len(words: int, cold: bool = False) -> dict:
    if cold:
        return {"words": words, "min_words": int(words * 0.7), "beats": 3, "lo": 6, "hi": max(8, words // 3)}
    return {"words": words, "min_words": int(words * 0.9), "beats": max(4, round(words / 30)), "lo": 18, "hi": 40}


def _sentences(text: str) -> list[str]:
    import re
    return [x for x in re.split(r"(?<=[.!?])\s+", text.strip()) if x]


def _overlap(a: str, b: str) -> float:
    import re
    wa, wb = set(re.findall(r"[a-z0-9']+", a.lower())), set(re.findall(r"[a-z0-9']+", b.lower()))
    return len(wa & wb) / max(1, min(len(wa), len(wb)))


def normalize(script: dict) -> dict:
    """Deterministic structure fixes the LLM keeps missing: a tight cold open and a late climax."""
    lf = config.channel()["long_form"]
    cold = script["chapters"][0]
    limit = int(lf["hook_seconds"] / 60 * lf["words_per_minute"])
    for b in cold["beats"]:
        b["climax"] = False
        b["pause_after"] = min(float(b.get("pause_after") or 0), 0.3)
    while sum(len(b["narration"].split()) for b in cold["beats"]) > limit and len(cold["beats"]) > 3:
        cold["beats"].pop(-2)  # keep the stakes line and the question
    for b in sorted(cold["beats"], key=lambda b: -len(b["narration"].split())):
        if sum(len(x["narration"].split()) for x in cold["beats"]) <= limit:
            break
        sent = _sentences(b["narration"])
        if len(sent) > 1:  # keep the sentence that carries the question/stakes
            b["narration"] = next((x for x in sent if "?" in x), sent[0])
    used = set()
    for b in cold["beats"]:  # at least 3 different shot types in the hook
        if b.get("shot") in used:
            b["shot"] = next(t for t in ("close", "wide", "aerial", "medium", "slow-motion", "macro") if t not in used)
        used.add(b.get("shot"))
    # climax lives in the last two chapters only
    chs = script["chapters"]
    for ch in chs[:-2]:
        for b in ch["beats"]:
            b["climax"] = False
    late = [b for ch in chs[-2:] for b in ch["beats"]]
    if late and not any(b.get("climax") for b in late):
        max(late, key=lambda b: int(b.get("tension", 0) or 0))["climax"] = True
    return number_beats(script)


def strip_flagged(script: dict) -> int:
    """Last resort for N4: delete the sentences the fact-checker flagged (false or uncertain)."""
    beats = \
        {b["id"]: (ch, b) for ch in script["chapters"] for b in ch["beats"]}
    removed = 0
    for i in (script.get("factcheck") or {}).get("issues", []):
        if i.get("verdict") not in ("false", "uncertain") or i.get("beat") not in beats:
            continue
        ch, b = beats[i["beat"]]
        keep = [x for x in _sentences(b["narration"]) if _overlap(x, i.get("claim", "")) < 0.6]
        if len(keep) == len(_sentences(b["narration"])):
            keep = []  # could not localise the claim: drop the whole line
        removed += 1
        if keep:
            b["narration"] = " ".join(keep)
        elif b in ch["beats"] and len(ch["beats"]) > 2:
            ch["beats"].remove(b)
        else:
            b["narration"] = ""
    return removed


def resume_failed(path) -> dict | None:
    """Re-use the last run's script when only deterministic fixes are needed (saves ~45 min of free-tier calls)."""
    from pathlib import Path
    path = Path(path)
    if not path.exists():
        return None
    script = normalize(json.loads(path.read_text()))
    if strip_flagged(script):
        script = normalize(script)
    for _ in range(2):  # strip whatever the fresh fact-check flags, then check again
        estimate_timings(script)
        script["factcheck"] = factcheck(script)
        script["quality"] = quality.check_script(script)
        if script["quality"]["passed"] or not strip_flagged(script):
            break
        script = normalize(script)
    print(f"  resumed last script: passed={script['quality']['passed']} {script['quality']['errors'][:6]}", flush=True)
    return script if script["quality"]["passed"] else None


def write_script(plan: dict, max_repairs: int = 2) -> dict:
    outline = write_outline(plan)
    outline_txt = json.dumps(outline, indent=1)
    lf = config.channel()["long_form"]

    cold_open = llm.complete_json(CHAPTER_PROMPT.format(
        outline=outline_txt, part="COLD OPEN (0:00-0:15). In medias res: the first 3 sentences drop the viewer into "
        "the tense standoff at the climax. Survival stakes within 5 seconds. End by asking the episode's question. "
        "4-5 different shots.",
        **_len(int(lf["hook_seconds"] / 60 * lf["words_per_minute"]) - 4, cold=True),
        extra="No channel intro. No background history. Do not reuse any past opening. The FIRST beat must "
              "state the survival stakes (who could die or lose everything) in under 12 words."), system=_sys())
    chapters = [{"title": "Cold open", "cold_open": True, "beats": cold_open}]
    for i, ch in enumerate(outline["chapters"]):
        extra = f"The final beat must deliver this twist as an open loop: {ch.get('ending_twist')}" if i < 4 else \
            "Resolve the question and land the thesis."
        target = max(int(ch.get("target_words") or 0), _chapter_words(outline))
        beats = llm.complete_json(CHAPTER_PROMPT.format(
            outline=outline_txt, part=f"CHAPTER {i + 1}: {ch['title']}. {ch['summary']}",
            **_len(target), extra=extra), system=_sys())
        got = _words(beats)
        if got < 0.85 * target:  # free models under-write: one targeted expansion pass
            print(f"  chapter {i + 1}: {got} of {target} words; expanding", flush=True)
            more = llm.complete_json(EXPAND_PROMPT.format(
                outline=outline_txt, beats=json.dumps(beats), got=got, words=target, add=target - got,
                n=max(3, round((target - got) / 30))), system=_sys())
            if isinstance(more, list) and _words(more) > got:
                beats = more
        chapters.append({"title": ch["title"], "beats": beats})

    tease = llm.complete_json(
        "Write the final 20 seconds as JSON {\"narration\": ..., \"pause_after\": 0.8}: a seamless bridge into the "
        f"companion episode \"{outline.get('bridge', {}).get('companion_episode')}\" in the same playlist, pointing to "
        "the end screen, ending on a question. New wording, not a template.\nOUTLINE:\n" + outline_txt, system=_sys())

    script = {**plan, "dry_run": config.dry_run(), "outline": outline, "chapters": chapters, "end_tease": tease,
              "titles": outline.get("titles", []), "facts": outline.get("facts", []),
              "thumbnail_concepts": outline.get("thumbnail_concepts", []),
              "short_ctas": outline.get("short_ctas", [])}
    script = normalize(number_beats(script))

    for _ in range(max_repairs):
        script["factcheck"] = factcheck(script)
        report = quality.check_script(script)
        script["quality"] = report
        if report["passed"]:
            return script
        print("  script gate issues:\n" + "\n".join(f"   - {e}" for e in report["errors"][:25]), flush=True)
        try:
            fixed = llm.complete_json(REPAIR_PROMPT.format(
                issues="\n".join(f"- {i}" for i in report["errors"]),
                draft=json.dumps({"chapters": script["chapters"], "end_tease": script["end_tease"],
                                  "titles": script["titles"], "thumbnail_concepts": script["thumbnail_concepts"]})),
                system=_sys(), max_tokens=60000)
        except llm.LLMError as exc:
            print(f"  repair pass failed: {exc}", flush=True)
            break
        if not isinstance(fixed, dict) or "chapters" not in fixed:
            break
        for k in ("chapters", "end_tease", "titles", "thumbnail_concepts"):
            if fixed.get(k):
                script[k] = fixed[k]
        script = normalize(number_beats(script))
    script["factcheck"] = factcheck(script)
    if strip_flagged(script):
        script = normalize(script)
        print("  removed fact-checker-flagged lines; re-checking", flush=True)
        script["factcheck"] = factcheck(script)
    script["quality"] = quality.check_script(script)
    return script


def factcheck(script: dict) -> dict:
    lines = "\n".join(f"{b['id']}: {b['narration']}" for _, _, b in iter_beats(script))
    return llm.complete_json(FACTCHECK_PROMPT.format(species=", ".join(script.get("species", [])), lines=lines),
                             temperature=0.0)


def number_beats(script: dict) -> dict:
    n = 0
    for ch in script["chapters"]:
        for b in ch["beats"]:
            n += 1
            b["id"] = f"b{n:03d}"
    return script


def iter_beats(script: dict):
    for ci, ch in enumerate(script["chapters"]):
        for b in ch["beats"]:
            yield ci, ch, b


def pause_of(b: dict) -> float:
    try:
        return max(0.35, min(2.0, float(b.get("pause_after", 0) or 0) + 0.35))
    except (TypeError, ValueError):
        return 0.55


def estimate_timings(script: dict, wpm: int | None = None) -> dict:
    """Fills beat['start'] / beat['dur'] from word counts. Voice synthesis later overwrites with real timings."""
    wpm = wpm or config.channel()["long_form"]["words_per_minute"]
    t = 0.0
    for _, _, b in iter_beats(script):
        speech = b["tts_dur"] if "tts_dur" in b else len(b["narration"].split()) / wpm * 60
        dur = speech + pause_of(b)
        b["start"], b["dur"] = round(t, 2), round(dur, 2)
        t += dur
    tease = script["end_tease"]
    tease["start"] = round(t, 2)
    tease["dur"] = round(tease.get("tts_dur", len(tease["narration"].split()) / wpm * 60) + 1.5, 2)
    tail = max(4.0, config.channel()["long_form"]["end_tease_seconds"] - tease["dur"])
    script["runtime_seconds"] = round(t + tease["dur"] + tail, 1)   # end screen needs >= 20 s with the bridge
    return script
