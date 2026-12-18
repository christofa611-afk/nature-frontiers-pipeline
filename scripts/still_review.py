"""Strict-review bake-off of Cloudflare image models: same EP.7 scenes, every image scored by the vision reviewer.

Only images that PASS review are kept as files; every score goes to results.json. Stops cleanly when the
daily free neurons run out (cheap models run first)."""
import json
import random
from pathlib import Path

from PIL import Image

from pipeline import qc_cpu, vision
from pipeline.visuals import zerogpu

out = Path("build/still_review")
out.mkdir(parents=True, exist_ok=True)
shots = json.loads(Path("scripts/sample_shots.json").read_text())
plan = [("klein", shots), ("dev", shots[1:2]), ("klein9b", shots[1:2]), ("phoenix", shots[1:2]),
        ("lucid", shots[1:2])]
results = []
for tier, group in plan:
    for s in group:
        model = zerogpu.STILL_MODELS[tier]
        body = {"prompt": s["prompt"][:1900], "width": 1024, "height": 576,
                "steps": 25 if tier == "phoenix" else (28 if tier == "dev" else 8)}
        row = {"model": model, "shot": s["id"]}
        try:
            raw = zerogpu._cf_run(model, body)
        except zerogpu.QuotaExhausted as exc:
            row["error"] = str(exc)
            results.append(row)
            print(row, flush=True)
            break
        except Exception as exc:  # noqa: BLE001
            row["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
            results.append(row)
            print(row, flush=True)
            continue
        f = out / f"{tier}_{s['id']}.jpg"
        f.with_suffix(".raw").write_bytes(raw)
        img = Image.open(f.with_suffix(".raw")).convert("RGB")
        f.with_suffix(".raw").unlink()
        img.save(f, quality=95)
        row["size"] = img.size
        row["clip"] = qc_cpu.score_images([img], s)
        row["vision"] = vision.review([img], s)
        row["pass"] = bool(row["clip"]["pass"] and row["vision"]["pass"])
        if not row["pass"]:
            f.unlink()
        results.append(row)
        print(json.dumps(row, default=str), flush=True)
(out / "results.json").write_text(json.dumps(results, indent=1, default=str))
for tier in dict.fromkeys(t for t, _ in plan):
    rs = [r for r in results if r["model"] == zerogpu.STILL_MODELS[tier] and "vision" in r]
    if rs:
        print(f"{tier}: {sum(r['pass'] for r in rs)}/{len(rs)} passed, realism "
              f"{[r['vision'].get('realism') for r in rs]}")

# --- Google AI Studio (Gemini API) image models: free only if this key's free tier allows them ---
import base64 as _b64  # noqa: E402
import os  # noqa: E402

import requests  # noqa: E402

key = os.environ.get("GEMINI_API_KEY", "").strip()
gem = []
if key:
    base = "https://generativelanguage.googleapis.com/v1beta"
    names = []
    tok = ""
    for _ in range(5):
        r = requests.get(f"{base}/models", params={"key": key, "pageSize": 1000, "pageToken": tok}, timeout=60)
        j = r.json()
        names += [m["name"] for m in j.get("models", [])]
        tok = j.get("nextPageToken", "")
        if not tok:
            break
    img_models = [n for n in names if "image" in n.lower() or "imagen" in n.lower()]
    print("Gemini API image-capable models visible to this key:", img_models, flush=True)
    s = shots[1]
    for n in img_models:
        row = {"model": n, "shot": s["id"]}
        try:
            if "imagen" in n:
                r = requests.post(f"{base}/{n}:predict", params={"key": key}, timeout=180,
                                  json={"instances": [{"prompt": s["prompt"][:1900]}],
                                        "parameters": {"sampleCount": 1, "aspectRatio": "16:9"}})
                data = (r.json().get("predictions") or [{}])[0].get("bytesBase64Encoded") if r.ok else None
            else:
                r = requests.post(f"{base}/{n}:generateContent", params={"key": key}, timeout=180,
                                  json={"contents": [{"parts": [{"text": s["prompt"][:1900]}]}],
                                        "generationConfig": {"responseModalities": ["IMAGE", "TEXT"],
                                                             "imageConfig": {"aspectRatio": "16:9"}}})
                data = None
                if r.ok:
                    for c in r.json().get("candidates", []):
                        for p in (c.get("content") or {}).get("parts", []):
                            if p.get("inlineData", {}).get("data"):
                                data = p["inlineData"]["data"]
            row["http"] = r.status_code
            if not data:
                row["error"] = r.text[:300] if not r.ok else "no image returned"
            else:
                f = out / f"gemini_{n.split('/')[-1]}_{s['id']}.jpg"
                f.write_bytes(_b64.b64decode(data))
                img = Image.open(f).convert("RGB")
                img.save(f, quality=95)
                row["size"] = img.size
                row["clip"] = qc_cpu.score_images([img], s)
                row["vision"] = vision.review([img], s)
                row["pass"] = bool(row["clip"]["pass"] and row["vision"]["pass"])
                if not row["pass"]:
                    f.unlink()
        except Exception as exc:  # noqa: BLE001
            row["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        gem.append(row)
        print(json.dumps(row, default=str), flush=True)
(out / "results.json").write_text(json.dumps(results + gem, indent=1, default=str))
