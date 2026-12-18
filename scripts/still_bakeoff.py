"""Lists Cloudflare text-to-image models and renders the same EP.7 scene with each, to pick the most photoreal."""
import base64
import json
import os
from pathlib import Path

import requests

acct, tok = os.environ["CLOUDFLARE_ACCOUNT_ID"].strip(), os.environ["CLOUDFLARE_API_TOKEN"].strip()
H = {"Authorization": f"Bearer {tok}"}
base = f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai"
r = requests.get(f"{base}/models/search", headers=H, params={"task": "Text-to-Image", "per_page": 100}, timeout=60)
models = [m["name"] for m in r.json().get("result", [])]
print("text-to-image models:", models)
out = Path("build/bakeoff")
out.mkdir(parents=True, exist_ok=True)
prompt = ("Wide shot of a lioness springing from a crumbling mud bank toward a churning brown river at dawn after "
          "heavy rain, Luangwa River, Zambia. Real wildlife documentary photograph, telephoto lens, natural muted "
          "colours, realistic fur texture and anatomy, overcast soft light")
for m in models:
    try:
        body = {"prompt": prompt, "width": 1024, "height": 576, "steps": 8}
        if "schnell" in m:
            body = {"prompt": prompt, "steps": 8}
        rr = requests.post(f"{base}/run/{m}", headers=H, json=body, timeout=180)
        if rr.headers.get("content-type", "").startswith("image/"):
            data = rr.content
        else:
            j = rr.json()
            if not j.get("success", True) or rr.status_code >= 400:
                # some models want multipart form data
                rr = requests.post(f"{base}/run/{m}", headers=H, files={k: (None, str(v)) for k, v in body.items()},
                                   timeout=180)
                j = rr.json() if not rr.headers.get("content-type", "").startswith("image/") else None
                if j is None:
                    data = rr.content
            if j is not None:
                img = (j.get("result") or {}).get("image")
                if not img:
                    print(m, "->", rr.status_code, json.dumps(j.get("errors"))[:200])
                    continue
                data = base64.b64decode(img)
        (out / (m.split("/")[-1] + ".jpg")).write_bytes(data)
        print(m, "-> OK", len(data))
    except Exception as exc:  # noqa: BLE001
        print(m, "-> error", type(exc).__name__, str(exc)[:200])
