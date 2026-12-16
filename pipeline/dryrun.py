"""Deterministic fake LLM used when NF_DRY_RUN=1, so the whole pipeline can run offline in CI.
It produces structurally valid output only; the narration is filler, never publishable."""
from __future__ import annotations

import hashlib
import json
import random
import re

WORDS = ("river mud reeds dusk heat dust bank shallows gravel current ripple patience instinct shadow "
         "jaw scent trail thirst season drought pool herd wind ridge silence pressure distance lioness "
         "crocodile cub water edge slope cover depth").split()


def _sentence(rng, n):
    return " ".join(rng.choice(WORDS) for _ in range(n)).capitalize() + "."


def _beats(rng, n, chapter, last_loop=True, peaks=(), climax=None):
    out = []
    for i in range(n):
        out.append({
            "narration": f"{_sentence(rng, 3)} {_sentence(rng, 15)}",
            "delivery": rng.choice(["hushed", "tense", "warm", "matter-of-fact", "awe"]),
            "pause_after": 0.8 if i % 3 == 0 else 0,
            "visual": f"{rng.choice(['lioness', 'crocodile', 'cub'])} at the {rng.choice(WORDS)}, chapter {chapter} beat {i}",
            "shot": rng.choice(["wide", "medium", "close", "macro", "aerial"]),
            "ambient": rng.choice(["river", "savanna", "reeds"]),
            "music": rng.choice(["calm", "tension", "pulse"]), "sfx": [rng.choice(["splash", "reeds", "whoosh"])],
            "open_loop": i == n // 2 or (i == n - 1 and last_loop),
            "tension": 10 if i in peaks else rng.randint(2, 6), "climax": i == climax})
    return out


def fake_llm(prompt: str, system: str = "") -> str:
    rng = random.Random(hashlib.md5(prompt.encode()).hexdigest())
    if "Plan episode" in prompt:
        return json.dumps({
            "logline": "A lioness must choose where her cubs drink.", "question": "Which bank is safe?",
            "universal_theme": "parental defense", "range_check": "Lions and Nile crocodiles share rivers across East and southern Africa.",
            "characters": [{"name_or_role": "lioness", "species": "lion", "age_or_size": "adult", "distinctive_look": "scar on left ear"}],
            "setting": {"place": "Luangwa River", "season": "dry season", "time_of_day": "dusk", "why_danger_exists": "Water shrinks to a few pools."},
            "framework": {"name": "the flood tells", "rule_of_three": ["slope", "cover", "depth"], "how_applied_twice": "x"},
            "false_resolution": "x", "climax": "the bank collapses and the jaws miss", "thesis": "New water, new rules.",
            "bridge": {"companion_episode": "Hippo pool politics", "line": "x"},
            "chapters": [{"title": t, "summary": "x", "target_words": 340, "ending_twist": "x"}
                         for t in ("The night the river rose", "Reading new water", "The false calm", "The countdown", "What the flood taught")],
            "facts": [{"claim": f"fact {i}", "source": "Journal of Zoology", "url": f"https://doi.org/10.1111/jzo.{i}"} for i in range(6)],
            "titles": ["Why Lions Fear Floodwater More Than Crocodiles",
                       "What Happens When a Crocodile Hunts a Flooded Bank",
                       "The Lioness Who Had to Re-Read the River"],
            "thumbnail_concepts": [{"predator": "crocodile", "predator_action": "surging from water", "threat": "lioness",
                                    "threat_reaction": "recoiling", "lighting": "storm light", "text": t, "completes_title": 0}
                                   for t in ("", "TOO LATE", "NEW WATER")],
            "short_ctas": ["See how it ends: the full story is linked below.",
                           "Tap the related video to find out if the cub made it."]})
    if "COLD OPEN" in prompt:
        b = _beats(rng, 4, 0, last_loop=False)
        b[0]["narration"] = "The river rose overnight. Now one cub may not survive."
        b[1]["narration"] = "Floodwater hides everything."
        b[2]["narration"] = "Somewhere under it, a crocodile is waiting."
        b[3]["narration"] = "Which bank can she trust now?"
        for i, s in enumerate(["wide", "close", "macro", "aerial"]):
            b[i]["shot"] = s
        return json.dumps(b)
    m = re.search(r"CHAPTER (\d)", prompt)
    if m:
        c = int(m.group(1))
        peaks = (18,) if c == 3 else ((8,) if c == 4 else ())
        return json.dumps(_beats(rng, 19, c, last_loop=c < 5, peaks=peaks, climax=12 if c == 4 else None))
    if "final 20 seconds" in prompt:
        return json.dumps({"narration": "The flood decided this river. But downstream, the hippos are about to decide "
                                        "the next one, and the lioness will need them to cross. Watch that episode next, "
                                        "on the end screen. Will they let her through?", "pause_after": 0.8})
    if "strict wildlife fact-checker" in prompt:
        return json.dumps({"matchup_real": True, "matchup_note": "documented", "issues": []})
    if "first two paragraphs of a YouTube description" in prompt:
        return ("Lion vs Nile crocodile after a flood: a lioness has to find safe water for her cubs when the river "
                "she knew changes overnight.\n\nWe follow how floodwater changes a crocodile's ambush and what lions "
                "read on a river bank before they drink.")
    if "Translate this YouTube title" in prompt:
        return json.dumps({"de": {"title": "Warum Löwen Hochwasser fürchten", "description": "Beschreibung"}})
    if "Translate these documentary" in prompt:
        ids = re.findall(r'"(b\d{3}|tease)"', prompt)
        return json.dumps({i: "Übersetzte Zeile." for i in ids})
    if "Shorts title" in prompt:
        return f"The Flood Hid the Crocodile, Part {rng.randint(1, 9)}"
    return "[]"
