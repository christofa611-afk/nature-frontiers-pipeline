"""One test clip through Cloudflare (first frame) -> ZeroGPU (motion) -> photoreal check. Output in build/zerogpu_test/."""
import json
from pathlib import Path

from pipeline.visuals import NEGATIVE, zerogpu

out = Path("build/zerogpu_test")
out.mkdir(parents=True, exist_ok=True)
shots = [{"id": "test_lioness", "kind": "video", "dur": 5, "negative": NEGATIVE, "species": ["lioness"],
          "prompt": "a lioness walking along a muddy riverbank at golden hour, low angle telephoto, Luangwa river, "
                    "photorealistic wildlife documentary footage, shot on a cinema camera"}]
n = zerogpu.generate(shots, out, max_clips=1)
print(json.dumps(shots, indent=1, default=str))
raise SystemExit(0 if n else 1)
