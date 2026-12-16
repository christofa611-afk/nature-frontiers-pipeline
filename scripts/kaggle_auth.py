"""Turns whatever is in the Kaggle secret into credentials the kaggle CLI understands.

Accepts: the full kaggle.json ({"username": ..., "key": ...}), a new-style Kaggle API token
(KAGGLE_API_TOKEN), or a bare legacy key (then KAGGLE_USERNAME must be set too).
Writes ~/.kaggle files and appends masked env vars to $GITHUB_ENV. Never prints a value.
"""
import json
import os
import re
import sys
from pathlib import Path

raw = (os.environ.get("NF_KAGGLE_RAW") or "").strip()
user = (os.environ.get("KAGGLE_USERNAME") or "").strip()
key = (os.environ.get("KAGGLE_KEY") or "").strip()
env_file = os.environ.get("GITHUB_ENV")
home = Path.home() / ".kaggle"
home.mkdir(exist_ok=True)
out = {}

if raw.startswith("{"):
    data = json.loads(raw)
    user, key = data.get("username", user), data.get("key", key)
elif raw and (raw.startswith("KGAT") or len(raw) > 40 or not re.fullmatch(r"[0-9a-f]{32}", raw)):
    out["KAGGLE_API_TOKEN"] = raw
    (home / "access_token").write_text(raw)
    (home / "access_token").chmod(0o600)
elif raw:
    key = raw

if not user and "KAGGLE_API_TOKEN" in out:
    # New-style tokens carry the account: ask Kaggle who owns it (no extra secret needed).
    os.environ["KAGGLE_API_TOKEN"] = out["KAGGLE_API_TOKEN"]
    try:
        from kaggle.api.kaggle_api_extended import KaggleApi
        api = KaggleApi()
        api.authenticate()
        user = (api.get_config_value("username") or "").strip()
    except Exception as e:  # noqa: BLE001
        print(f"Could not look up Kaggle username from token: {type(e).__name__}: {str(e)[:120]}")

if user and key:
    (home / "kaggle.json").write_text(json.dumps({"username": user, "key": key}))
    (home / "kaggle.json").chmod(0o600)
    out["KAGGLE_KEY"] = key
if user:
    out["KAGGLE_USERNAME"] = user

for k, v in out.items():
    print(f"::add-mask::{v}") if k != "KAGGLE_USERNAME" else None
if env_file:
    with open(env_file, "a") as fh:
        for k, v in out.items():
            fh.write(f"{k}={v}\n")

kind = "kaggle.json" if raw.startswith("{") else ("api token" if "KAGGLE_API_TOKEN" in out else ("legacy key" if raw else "none"))
print(f"Kaggle credential type: {kind}; username known: {bool(user)}")
if not out:
    sys.exit("No Kaggle credential found (secret NATURE_FRONTIERS_KAGGLE_API or KAGGLE_KEY).")
