"""Cloudflare R2 media store (free tier: 10 GB stored, no egress fees).

Keeps every finished clip, voice line and render between the daily runs, one file at a time, so a run only
uploads what is new (the release-tar checkpoint re-uploads everything). Used automatically when these
secrets exist: CLOUDFLARE_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY (bucket: R2_BUCKET, default nf-media).
"""
from __future__ import annotations

import os
from pathlib import Path


def configured() -> bool:
    return all(os.environ.get(k) for k in ("CLOUDFLARE_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY"))


def _client():
    import boto3
    return boto3.client("s3", endpoint_url=f"https://{os.environ['CLOUDFLARE_ACCOUNT_ID'].strip()}.r2.cloudflarestorage.com",
                        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"].strip(),
                        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"].strip(), region_name="auto")


def _bucket() -> str:
    return os.environ.get("R2_BUCKET", "nf-media")


def _remote(c, prefix: str) -> dict[str, int]:
    out, token = {}, None
    while True:
        kw = {"Bucket": _bucket(), "Prefix": prefix}
        if token:
            kw["ContinuationToken"] = token
        r = c.list_objects_v2(**kw)
        out.update({o["Key"]: o["Size"] for o in r.get("Contents", [])})
        if not r.get("IsTruncated"):
            return out
        token = r["NextContinuationToken"]


def sync_up(folder: Path, prefix: str) -> int:
    """Uploads files that are new or changed in size. Returns how many were uploaded."""
    c = _client()
    have = _remote(c, prefix)
    n = 0
    for f in sorted(p for p in folder.rglob("*") if p.is_file()):
        key = f"{prefix}/{f.relative_to(folder).as_posix()}"
        if have.get(key) != f.stat().st_size:
            c.upload_file(str(f), _bucket(), key)
            n += 1
    return n


def sync_down(prefix: str, folder: Path) -> int:
    c = _client()
    n = 0
    for key, size in _remote(c, prefix).items():
        dest = folder / key[len(prefix) + 1:]
        if dest.exists() and dest.stat().st_size == size:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        c.download_file(_bucket(), key, str(dest))
        n += 1
    return n
