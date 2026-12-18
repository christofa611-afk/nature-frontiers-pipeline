"""One test clip through Cloudflare (first frame) -> ZeroGPU (motion) -> photoreal check. Output in build/zerogpu_test/."""
import json
from pathlib import Path

from pipeline.visuals import NEGATIVE, zerogpu

import os

import requests

v = requests.get("https://api.cloudflare.com/client/v4/user/tokens/verify", timeout=30,
                 headers={"Authorization": f"Bearer {os.environ.get('CLOUDFLARE_API_TOKEN', '').strip()}"})
print("Cloudflare token check:", v.status_code, [(e.get("code"), e.get("message")) for e in v.json().get("errors", [])],
      (v.json().get("result") or {}).get("status"))
acct = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
print("account id looks like a 32-char hex id:", len(acct) == 32 and all(c in "0123456789abcdef" for c in acct.lower()))
out = Path("build/zerogpu_test")
out.mkdir(parents=True, exist_ok=True)
shots = [{"id": "test_lioness", "kind": "video", "dur": 5, "negative": NEGATIVE, "species": ["lioness"],
          "prompt": "a lioness walking along a muddy riverbank at golden hour, low angle telephoto, Luangwa river, "
                    "photorealistic wildlife documentary footage, shot on a cinema camera"}]
sample = Path("scripts/sample_shots.json")
if sample.exists():   # real EP.7 scenes
    shots = json.loads(sample.read_text())
    for s in shots:
        s["id"] = s["id"] + "_v2"
        s["kind"] = "video"
        s.pop("file", None)
n = zerogpu.generate(shots, out, max_clips=len(shots))
print(json.dumps(shots, indent=1, default=str))
(out / "results_v2.json").write_text(json.dumps(shots, indent=1, default=str))
raise SystemExit(0 if n else 1)
