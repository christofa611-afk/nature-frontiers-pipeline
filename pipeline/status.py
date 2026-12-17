"""Daily status report: turns the produce log into one short comment on the pinned
"Daily production status" issue, so the owner can see each day what happened, without reading logs.

  python -m pipeline.status build/produce.log <exit_code>
"""
from __future__ import annotations

import datetime as dt
import re
import sys
from pathlib import Path

import requests

TITLE = "Daily production status"


def summarize(log: str, code: int) -> dict:
    s: dict = {"code": code, "problems": [], "notes": []}
    if m := re.search(r"== producing (\S+): (.+)", log):
        s["episode"], s["idea"] = m.group(1), m.group(2).strip()
    if "nothing to resume; a new episode starts on" in log:
        s["idle"] = True
    if m := re.findall(r"VISUALS IN PROGRESS: (\d+)/(\d+)", log):
        s["clips_done"], s["clips_total"] = map(int, m[-1])
    zg = re.findall(r"ZeroGPU made (\d+) clips", log)
    s["zerogpu_today"] = sum(map(int, zg))
    s["kaggle_today"] = sum(map(int, re.findall(r"Kaggle made (\d+) clips", log)))
    if m := re.search(r"review issue: (\S+)", log):
        s["review"] = m.group(1)
    for pat, note in [(r"free quota used for today", "Hugging Face free GPU minutes for today used up"),
                      (r"using Cloudflare Workers AI", "Gemini quota out; script work switched to Cloudflare"),
                      (r"falling back to local|run_local|queue timeout", "Kaggle GPU busy or out of weekly quota"),
                      (r"checkpoint saved", "progress saved for tomorrow")]:
        if re.search(pat, log) and note not in s["notes"]:
            s["notes"].append(note)
    for line in log.splitlines():
        if re.search(r"GATE FAILED|VOICE MISSING|SHOT UNIQUENESS FAILED|Traceback|Error:", line):
            s["problems"].append(line.strip()[:200])
    s["problems"] = s["problems"][:6]
    return s


def deadline_line(s: dict) -> str:
    from . import schedule
    try:
        slot = schedule.next_free("long")
    except Exception:  # noqa: BLE001
        return ""
    days = (slot.date() - dt.datetime.now(dt.timezone.utc).date()).days
    line = f"Next long-video slot: {slot:%a %d %b %H:%M} UTC ({days} days)."
    if "clips_total" in s and s["clips_total"]:
        left = s["clips_total"] - s["clips_done"]
        per_day = max(1, s.get("zerogpu_today", 0) + s.get("kaggle_today", 0))
        need_days = -(-left // per_day)
        ok = need_days <= max(0, days - 1)
        line += (f" {left} clips to go at ~{per_day}/day: " +
                 ("on track." if ok else f"**AT RISK** (needs ~{need_days} days, review needs 1 day before)."))
    return line


def render(s: dict) -> str:
    today = dt.datetime.now(dt.timezone.utc).strftime("%a %d %b %Y")
    if s.get("idle"):
        head = "⏸️ Nothing to do today (no open episode; a new one starts on Thursday)."
    elif s.get("review"):
        head = f"✅ Episode finished and waiting for your review: {s['review']}"
    elif s["code"] == 0 and "clips_total" in s:
        head = f"🟡 In progress: {s['clips_done']}/{s['clips_total']} clips made so far."
    elif s["code"] == 0:
        head = "✅ Run finished."
    else:
        head = "❌ Run failed. It retries automatically tomorrow; details below."
    out = [f"### {today}", head]
    if s.get("episode"):
        out.append(f"Episode: `{s['episode']}`: {s.get('idea', '')}")
    out.append(f"Clips made today: {s.get('zerogpu_today', 0)} via Hugging Face, {s.get('kaggle_today', 0)} via Kaggle.")
    if dl := deadline_line(s):
        out.append(dl)
    out += [f"- {n}" for n in s["notes"]]
    if s["problems"]:
        out.append("Problems:")
        out += [f"- `{p}`" for p in s["problems"]]
    out.append("_Nothing is ever uploaded without your `approved` label._")
    return "\n".join(out)


def post(body: str) -> str:
    from .review import API, _h, _repo
    r = requests.get(f"{API}/repos/{_repo()}/issues", headers=_h(), timeout=60,
                     params={"state": "open", "labels": "status", "per_page": 20})
    r.raise_for_status()
    issue = next((i for i in r.json() if i["title"] == TITLE), None)
    if issue is None:
        issue = requests.post(f"{API}/repos/{_repo()}/issues", headers=_h(), timeout=60, json={
            "title": TITLE, "labels": ["status"],
            "body": "One comment per day from the automatic production run: what was made, what is left, "
                    "whether the next episode is on track, and any problem that needs you."}).json()
    requests.post(issue["comments_url"], headers=_h(), timeout=60, json={"body": body}).raise_for_status()
    return issue["html_url"]


if __name__ == "__main__":
    log = Path(sys.argv[1]).read_text(errors="replace") if Path(sys.argv[1]).exists() else ""
    body = render(summarize(log, int(sys.argv[2])))
    print(body)
    print("status:", post(body))
