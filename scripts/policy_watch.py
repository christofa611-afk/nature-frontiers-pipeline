"""Weekly YouTube policy watch (owner rule, Dec 16 2026).

Fetches each official policy page in config/policy_sources.yaml, reduces it to plain text, and compares it
with the last snapshot in state/policy/. On a change it saves the new snapshot and opens ONE GitHub issue
with the changed lines and (if a Gemini key is set) a proposed update to docs/RULES.md and the gates.
It never edits the rules itself: the owner approves every rule change.
"""
from __future__ import annotations

import difflib
import hashlib
import html
import json
import os
import re
import sys
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
SNAP = ROOT / "state" / "policy"
UA = {"User-Agent": "nf-policy-watch/1.0", "Accept-Language": "en"}


def page_text(url: str) -> str:
    r = requests.get(url, headers=UA, timeout=60)
    r.raise_for_status()
    t = re.sub(r"(?is)<(script|style|noscript|svg|header|footer|nav)[^>]*>.*?</\1>", " ", r.text)
    main = re.search(r"(?is)<(article|main)[^>]*>(.*)</\1>", t)
    t = main.group(2) if main else t
    t = re.sub(r"(?i)<br\s*/?>|</(p|li|h\d|div|tr)>", "\n", t)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    lines = [re.sub(r"\s+", " ", l).strip() for l in t.splitlines()]
    return "\n".join(l for l in lines if len(l) > 2)


def propose(changes: list[tuple[str, str, str]]) -> str:
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return "_No Gemini key: review the diff manually._"
    sys.path.insert(0, str(ROOT))
    from pipeline import llm
    rules = (ROOT / "docs" / "YOUTUBE_POLICY.md").read_text()[:12000]
    diffs = "\n\n".join(f"### {sid} ({url})\n{d[:6000]}" for sid, url, d in changes)
    try:
        return llm.complete(
            "YouTube changed the policy pages below (unified diffs). Compare with the channel's permanent rules. "
            "List: (1) what changed in plain words, (2) whether any channel rule or automated gate must change, "
            "with the exact proposed wording, (3) anything that needs action on already-published videos. "
            "If nothing material changed (layout, dates, links), say so in one line. Be factual; quote the page.\n\n"
            f"CHANNEL RULES:\n{rules}\n\nCHANGES:\n{diffs}", temperature=0.1)
    except Exception as exc:  # noqa: BLE001
        return f"_Proposal failed ({type(exc).__name__}); review the diff manually._"


def main() -> int:
    SNAP.mkdir(parents=True, exist_ok=True)
    sources = yaml.safe_load((ROOT / "config" / "policy_sources.yaml").read_text())["sources"]
    changes, errors, first = [], [], []
    for s in sources:
        f = SNAP / f"{s['id']}.txt"
        try:
            new = page_text(s["url"])
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{s['id']}: {type(exc).__name__}")
            continue
        if len(new) < 300:
            errors.append(f"{s['id']}: page text too short ({len(new)} chars), not saved")
            continue
        if not f.exists():
            first.append(s["id"])
        else:
            old = f.read_text()
            if hashlib.sha256(old.encode()).hexdigest() != hashlib.sha256(new.encode()).hexdigest():
                d = "\n".join(difflib.unified_diff(old.splitlines(), new.splitlines(), "before", "now", n=1, lineterm=""))
                changes.append((s["id"], s["url"], d))
        f.write_text(new)
    print(f"baseline saved: {first}; changed: {[c[0] for c in changes]}; errors: {errors}")
    if changes and os.environ.get("GITHUB_TOKEN"):
        body = ["**YouTube policy pages changed.** Nothing in the pipeline was changed automatically. "
                "Review the proposal below; to apply it, comment `apply` and Claude/you update docs/RULES.md "
                "and the gates, then close this issue.", "", "## Proposed rule updates", propose(changes), "",
                "## Changed pages"]
        for sid, url, d in changes:
            body += [f"<details><summary>{sid} — {url}</summary>\n\n```diff\n{d[:20000]}\n```\n</details>"]
        if errors:
            body += ["", f"Could not read: {', '.join(errors)}"]
        repo = os.environ["GITHUB_REPOSITORY"]
        r = requests.post(f"https://api.github.com/repos/{repo}/issues",
                          headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"},
                          json={"title": f"YouTube policy change: {', '.join(c[0] for c in changes)}",
                                "body": "\n".join(body)[:65000], "labels": ["policy-change"]}, timeout=60)
        r.raise_for_status()
        print("issue:", r.json()["html_url"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
