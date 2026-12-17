"""Checks the free Cloudflare services the pipeline uses. Prints status only, never key values."""
import os
import tempfile
from pathlib import Path

from pipeline import llm, r2

try:
    out = llm._complete("cloudflare", "Reply with exactly: ok", "", 0.0, 10, False)
    print("Workers AI LLM (Llama 3.3 70B):", "OK" if "ok" in out.lower() else f"answered {out[:40]!r}")
except Exception as exc:  # noqa: BLE001
    print("Workers AI LLM: FAILED", type(exc).__name__, str(exc)[:200])

if r2.configured():
    try:
        d = Path(tempfile.mkdtemp())
        (d / "hello.txt").write_text("nature frontiers")
        r2.sync_up(d, "healthcheck")
        e = Path(tempfile.mkdtemp())
        r2.sync_down("healthcheck", e)
        print("R2 storage:", "OK" if (e / "hello.txt").read_text() == "nature frontiers" else "mismatch")
    except Exception as exc:  # noqa: BLE001
        print("R2 storage: FAILED", type(exc).__name__, str(exc)[:200])
else:
    print("R2 storage: not set up (R2_ACCESS_KEY_ID / R2_SECRET_ACCESS_KEY secrets missing)")
