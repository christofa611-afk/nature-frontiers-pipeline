"""Loads config/*.yaml and exposes repo paths."""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
STATE_DIR = ROOT / "state"
if os.environ.get("NF_DRY_RUN", "0") == "1":   # dry runs must never write the real, committed state
    STATE_DIR = ROOT / "build" / "_dryrun_state"
BUILD_DIR = Path(os.environ.get("NF_BUILD_DIR", ROOT / "build"))


@lru_cache(maxsize=None)
def channel() -> dict:
    return yaml.safe_load((CONFIG_DIR / "channel.yaml").read_text())


@lru_cache(maxsize=None)
def series() -> dict:
    return yaml.safe_load((CONFIG_DIR / "series.yaml").read_text())


@lru_cache(maxsize=None)
def style_bible() -> str:
    return (CONFIG_DIR / "style_bible.md").read_text()


@lru_cache(maxsize=None)
def gore_lexicon() -> list[str]:
    path = ROOT / channel()["policy"]["banned_visual_terms_file"]
    return [
        line.strip().lower()
        for line in path.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]


@dataclass
class EpisodePaths:
    episode_id: str

    @property
    def build(self) -> Path:
        p = BUILD_DIR / self.episode_id
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def state(self) -> Path:
        p = STATE_DIR / "episodes" / self.episode_id
        p.mkdir(parents=True, exist_ok=True)
        return p

    def sub(self, name: str) -> Path:
        p = self.build / name
        p.mkdir(parents=True, exist_ok=True)
        return p


def dry_run() -> bool:
    """NF_DRY_RUN=1 replaces every network call with local placeholders (used by tests/CI)."""
    return os.environ.get("NF_DRY_RUN", "0") == "1"


def policy_lexicon() -> dict[str, list[str]]:
    """Sections of config/policy_lexicon.txt (ymyl, likeness, profanity)."""
    out: dict[str, list[str]] = {}
    sec = "misc"
    for line in (ROOT / "config" / "policy_lexicon.txt").read_text().splitlines():
        line = line.strip().lower()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            sec = line[1:-1]
            continue
        out.setdefault(sec, []).append(line)
    return out
