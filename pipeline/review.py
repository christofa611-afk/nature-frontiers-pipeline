"""Human review gate.

Nothing is uploaded to YouTube until the channel owner has watched the render and approved it.
  1. `produce` puts the full render, Short, thumbnails, dubbed tracks and metadata on a DRAFT
     GitHub release (private to the repo) and opens a review issue with a checklist.
  2. The owner watches the video, ticks every box, and adds the `approved` label.
  3. publish.yml runs only if the label was added by the owner AND every box is ticked.
To reject, add `changes-requested` and write what to fix; `produce --episode <id> --redo` rebuilds.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import requests

API = "https://api.github.com"

CHECKLIST = [
    "I watched the whole long video; story, facts and pacing are right",
    "No blood, wounds, gore or prolonged suffering in any frame, the Short, or any thumbnail",
    "Animals look natural (no extra limbs, warped faces, morphing) in every shot",
    "AI disclosure label is visible at the start; the description starts with the AI disclosure",
    "Thumbnails A, B and C are different from each other, honest to the video, and not generic",
    "Title is accurate (no promise the video doesn't keep)",
    "Facts spot-checked against the listed sources",
    "Both Shorts end on a cliffhanger before the climax, have the AI label and a spoken link to the full video",
    "Narration sounds like me, natural and expressive, with no glitches or mispronunciations",
    "Nothing is reused from other creators, documentaries or news footage",
    "No garbled on-screen text, no identifiable real people, no health/money/political advice (Y4, Y5)",
    "Advertiser-friendly: no profanity, shock clips or distressing scenes; Altered content = Yes in Studio (Y1, Y7)",
]


def _h():
    return {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}", "Accept": "application/vnd.github+json"}


def _repo():
    return os.environ["GITHUB_REPOSITORY"]


def script_markdown(script: dict) -> str:
    from .assemble import _ts

    out = [f"# {script['series_title']} - Ep. {script['episode_number']}", "", f"_{script['outline'].get('logline', '')}_", ""]
    for ch in script["chapters"]:
        out.append(f"## {ch['title']}")
        for b in ch["beats"]:
            flags = " ".join(f for f, k in (("[TWIST]", "open_loop"), ("[CLIMAX]", "climax")) if b.get(k))
            cue = f"[{b.get('delivery', '')}{', pause ' + str(b['pause_after']) + 's' if b.get('pause_after') else ''}]"
            out.append(f"- `{_ts(b['start'], srt=False)}` {cue} {b['narration']} {flags}  \n  _visual: {b['visual']}_")
        out.append("")
    out += ["## End tease", script["end_tease"]["narration"], "", "## Sources"]
    out += [f"- {f['claim']} - {f['source']}" for f in script.get("facts", [])]
    return "\n".join(out)


def create_release(episode_id: str, files: list[Path]) -> dict:
    r = requests.post(f"{API}/repos/{_repo()}/releases", headers=_h(), json={
        "tag_name": f"ep-{episode_id}", "name": f"Review: {episode_id}", "draft": True,
        "body": "Review package. Not published anywhere."}, timeout=60)
    r.raise_for_status()
    rel = r.json()
    upload = rel["upload_url"].split("{")[0]
    for f in files:
        with open(f, "rb") as fh:
            requests.post(upload, headers={**_h(), "Content-Type": "application/octet-stream"},
                          params={"name": f.name}, data=fh, timeout=3600).raise_for_status()
    return rel


def open_issue(episode_id: str, summary: dict, release_url: str) -> str:
    q = summary["quality"]
    body = [
        f"## Review: {summary['title']}",
        f"Series **{summary['series_title']}**, episode {summary['episode_number']} · runtime "
        f"{summary['runtime_seconds'] / 60:.1f} min · planned slot **{summary['slot']}** (UTC) · "
        f"Short slot **{summary['short_slot']}**",
        "",
        f"**Files:** [draft release]({release_url}) (full video, Short, thumbnails A/B/C, captions, dubbed tracks, script)",
        "",
        "### Automated gates (all passed)",
        f"- Script quality: {len(q['errors'])} errors, warnings: {'; '.join(q['warnings']) or 'none'}",
        f"- Originality distance vs nearest past script: {q['originality_distance']} ({q.get('nearest') or 'first episode'})",
        f"- Uniqueness (thumbnails, frames, titles vs all past uploads): passed",
        f"- Render: {summary['render']['duration']:.0f}s, {summary['render']['lufs']} LUFS",
        f"- Fallback sounds or placeholder visuals used: {summary.get('fallbacks') or 'none'}",
        "",
        "### Titles for Test & Compare",
        *[f"{'ABC'[i]}. {t}" for i, t in enumerate(summary["test_titles"])],
        "",
        "### Owner checklist (tick every box, then add the `approved` label)",
        *[f"- [ ] {c}" for c in CHECKLIST],
        "",
        "<details><summary>After publish, 4 Studio steps the API can't do</summary>",
        "",
        "1. Test & compare: upload thumbnails B and C (and titles B, C) next to A.",
        "2. End screen: import from the previous episode, pointing to the next episode + the series playlist.",
        "3. Each Short > Related video: pick this long episode.",
        "4. Languages > Add audio: upload the dubbed tracks from the release.",
        "</details>",
        "",
        f"<!-- episode:{episode_id} -->",
    ]
    r = requests.post(f"{API}/repos/{_repo()}/issues", headers=_h(), json={
        "title": f"[Review] {summary['title']}", "body": "\n".join(body), "labels": ["review"]}, timeout=60)
    r.raise_for_status()
    return r.json()["html_url"]


def approval_ok(issue: dict, label_sender: str, owner: str) -> tuple[bool, str]:
    if label_sender.lower() != owner.lower():
        return False, f"`approved` was added by {label_sender}, not the channel owner"
    unchecked = re.findall(r"- \[ \] (.+)", issue.get("body") or "")
    if unchecked:
        return False, "unticked: " + "; ".join(unchecked)
    m = re.search(r"<!-- episode:(.+?) -->", issue.get("body") or "")
    if not m:
        return False, "issue has no episode marker"
    return True, m.group(1)


def open_record_issue(episode_id: str, script: dict) -> str:
    """Record mode: asks the owner to record the script, then production resumes on upload."""
    body = [
        f"## Please record: {script['titles'][0] if script.get('titles') else episode_id}",
        "The script passed every automatic gate. Record it in your own voice, then upload the file(s) to "
        f"`voice/inbox/{episode_id}/` (Add file > Upload files). Production resumes automatically.",
        "", "Tips: quiet room, 20-30 cm from the mic, one take per chapter is fine; follow the pause and delivery "
        "marks. Retakes are OK: the aligner follows the script.", "", script_markdown(script),
        f"\n<!-- record:{episode_id} -->"]
    r = requests.post(f"{API}/repos/{_repo()}/issues", headers=_h(), json={
        "title": f"[Record] {episode_id}", "body": "\n".join(body)[:65000], "labels": ["record"]}, timeout=60)
    r.raise_for_status()
    return r.json()["html_url"]


def comment(issue_number: int, text: str) -> None:
    requests.post(f"{API}/repos/{_repo()}/issues/{issue_number}/comments", headers=_h(),
                  json={"body": text}, timeout=60).raise_for_status()


def write_local(outdir: Path, summary: dict) -> Path:
    """Used when there's no GitHub token (local runs): writes the review issue body to a file."""
    p = outdir / "REVIEW.md"
    p.write_text(json.dumps(summary, indent=1, default=str) + "\n\n" + "\n".join(f"- [ ] {c}" for c in CHECKLIST))
    return p
