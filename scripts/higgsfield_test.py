"""Owner-approved paid test: 3 EP.7 scenes through Higgsfield image-to-video + strict review."""
import json
from pathlib import Path

from pipeline.visuals import higgsfield

if not higgsfield.available():
    raise SystemExit("HIGGSFIELD_KEY secret is not set")
out = Path("build/higgsfield_test")
out.mkdir(parents=True, exist_ok=True)
shots = json.loads(Path("scripts/sample_shots.json").read_text())
for s in shots:
    s["id"], s["kind"] = s["id"] + "_hf", "video"
    s.pop("file", None)
r = higgsfield.generate(shots, out, max_clips=len(shots))
(out / "results_hf.json").write_text(json.dumps({"summary": r, "shots": shots}, indent=1, default=str))
print(json.dumps(r))
raise SystemExit(0 if r["made"] else 1)
