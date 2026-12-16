"""YouTube Data / Analytics / Reporting API calls.

Auth: an OAuth refresh token for the channel owner, stored as GitHub secrets
YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN (see docs/SETUP.md, created once with
`python -m pipeline.cli auth`). Nothing here runs until the owner adds those secrets.

Quota (default 10,000 units/day): videos.insert ~1,600, thumbnails.set 50, captions.insert 400,
playlistItems.insert 50, videos.update 50. Two uploads a day fit comfortably.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import os
from pathlib import Path

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


def _creds():
    from google.oauth2.credentials import Credentials

    return Credentials(
        None, refresh_token=os.environ["YT_REFRESH_TOKEN"], token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YT_CLIENT_ID"], client_secret=os.environ["YT_CLIENT_SECRET"], scopes=SCOPES)


def yt():
    from googleapiclient.discovery import build
    return build("youtube", "v3", credentials=_creds(), cache_discovery=False)


def analytics():
    from googleapiclient.discovery import build
    return build("youtubeAnalytics", "v2", credentials=_creds(), cache_discovery=False)


def reporting():
    from googleapiclient.discovery import build
    return build("youtubereporting", "v1", credentials=_creds(), cache_discovery=False)


def authorize_interactive(client_secrets: str) -> str:
    """Run once on your own computer; prints the refresh token to store as a secret."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(client_secrets, SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    return creds.refresh_token


# ---------- upload ----------------------------------------------------------------------------

def upload(video: Path, meta: dict, publish_at: dt.datetime | None) -> str:
    from googleapiclient.http import MediaFileUpload

    body = {
        "snippet": {
            "title": meta["title"][:100], "description": meta["description"], "tags": meta.get("tags", []),
            "categoryId": meta.get("category_id", "15"), "defaultLanguage": meta.get("default_language", "en"),
            "defaultAudioLanguage": "en",
        },
        "status": {
            "privacyStatus": "private",            # always private; publishAt makes it go public later
            "selfDeclaredMadeForKids": bool(meta.get("made_for_kids", False)),
            "containsSyntheticMedia": bool(meta.get("contains_synthetic_media", True)),
            "embeddable": True, "license": "youtube",
        },
    }
    if publish_at:
        body["status"]["publishAt"] = publish_at.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    if meta.get("localizations"):
        body["localizations"] = meta["localizations"]
    parts = "snippet,status" + (",localizations" if meta.get("localizations") else "")
    req = yt().videos().insert(part=parts, body=body,
                               media_body=MediaFileUpload(str(video), chunksize=16 * 1024 * 1024, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    return resp["id"]


def set_thumbnail(video_id: str, image: Path):
    from googleapiclient.http import MediaFileUpload
    yt().thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(image))).execute()


def add_captions(video_id: str, srt: Path, lang: str = "en", name: str = ""):
    from googleapiclient.http import MediaFileUpload
    yt().captions().insert(part="snippet", body={"snippet": {"videoId": video_id, "language": lang, "name": name}},
                           media_body=MediaFileUpload(str(srt))).execute()


def ensure_playlist(title: str, description: str) -> str:
    api = yt()
    page = None
    while True:
        res = api.playlists().list(part="snippet", mine=True, maxResults=50, pageToken=page).execute()
        for p in res.get("items", []):
            if p["snippet"]["title"].strip().lower() == title.strip().lower():
                return p["id"]
        page = res.get("nextPageToken")
        if not page:
            break
    return api.playlists().insert(part="snippet,status", body={
        "snippet": {"title": title, "description": description, "defaultLanguage": "en"},
        "status": {"privacyStatus": "public"}}).execute()["id"]


def add_to_playlist(playlist_id: str, video_id: str):
    yt().playlistItems().insert(part="snippet", body={"snippet": {
        "playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": video_id}}}).execute()


def update_metadata(video_id: str, title: str | None = None, description: str | None = None):
    api = yt()
    cur = api.videos().list(part="snippet", id=video_id).execute()["items"][0]["snippet"]
    snippet = {k: cur[k] for k in ("title", "description", "categoryId", "tags", "defaultLanguage") if k in cur}
    if title:
        snippet["title"] = title[:100]
    if description:
        snippet["description"] = description
    api.videos().update(part="snippet", body={"id": video_id, "snippet": snippet}).execute()


# ---------- analytics -------------------------------------------------------------------------

def video_stats(start: dt.date, end: dt.date, long_form_only: bool = True) -> list[dict]:
    """Per-video views, watch time and average % viewed. Uses creatorContentType to keep long-form only."""
    kw = dict(ids="channel==MINE", startDate=start.isoformat(), endDate=end.isoformat(),
              metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained",
              dimensions="video", sort="-estimatedMinutesWatched", maxResults=200)
    if long_form_only:
        kw["filters"] = "creatorContentType==VIDEO_ON_DEMAND"
    res = analytics().reports().query(**kw).execute()
    cols = [h["name"] for h in res["columnHeaders"]]
    return [dict(zip(cols, row)) for row in res.get("rows", [])]


def channel_watch_hours(start: dt.date, end: dt.date) -> float:
    res = analytics().reports().query(
        ids="channel==MINE", startDate=start.isoformat(), endDate=end.isoformat(),
        metrics="estimatedMinutesWatched", filters="creatorContentType==VIDEO_ON_DEMAND").execute()
    rows = res.get("rows") or [[0]]
    return rows[0][0] / 60


REACH_REPORT = "channel_reach_basic_a1"


def ensure_reach_job() -> str:
    api = reporting()
    for j in api.jobs().list().execute().get("jobs", []):
        if j["reportTypeId"] == REACH_REPORT:
            return j["id"]
    return api.jobs().create(body={"reportTypeId": REACH_REPORT, "name": "nf-reach"}).execute()["id"]


def reach_ctr(days: int = 28) -> dict[str, dict]:
    if os.environ.get("NF_CTR_CSV"):            # fallback: Studio > Analytics > Advanced > export
        return _ctr_from_studio_csv(Path(os.environ["NF_CTR_CSV"]))
    return _reach_ctr_api(days)


def _ctr_from_studio_csv(path: Path) -> dict[str, dict]:
    out = {}
    for row in csv.DictReader(path.open(encoding="utf-8-sig")):
        vid = row.get("Content") or row.get("Video")
        imp = int(float(row.get("Impressions", 0) or 0))
        ctr = float((row.get("Impressions click-through rate (%)") or 0)) / 100
        if vid and vid != "Total":
            out[vid] = {"impressions": imp, "ctr": ctr}
    return out


def _reach_ctr_api(days: int) -> dict[str, dict]:
    """Impressions and impressions CTR per video from the bulk Reporting API (daily CSVs).

    Returns {video_id: {"impressions": int, "ctr": float}}. The reach job must have been created
    (ensure_reach_job) at least a couple of days earlier for reports to exist.
    """
    import requests
    from google.auth.transport.requests import Request

    creds = _creds()
    creds.refresh(Request())
    api = reporting()
    job = ensure_reach_job()
    since = (dt.datetime.utcnow() - dt.timedelta(days=days)).strftime("%Y-%m-%dT00:00:00Z")
    reports = api.jobs().reports().list(jobId=job, startTimeAtOrAfter=since).execute().get("reports", [])
    agg: dict[str, dict] = {}
    for r in reports:
        data = requests.get(r["downloadUrl"], headers={"Authorization": f"Bearer {creds.token}"}, timeout=300)
        data.raise_for_status()
        buf = io.BytesIO(data.content)
        for row in csv.DictReader(io.StringIO(buf.getvalue().decode())):
            vid = row.get("video_id")
            imp = int(float(row.get("video_thumbnail_impressions", 0) or 0))
            clicks = float(row.get("video_thumbnail_impressions_ctr", 0) or 0) * imp
            a = agg.setdefault(vid, {"impressions": 0, "clicks": 0.0})
            a["impressions"] += imp
            a["clicks"] += clicks
    return {v: {"impressions": a["impressions"], "ctr": a["clicks"] / a["impressions"] if a["impressions"] else 0}
            for v, a in agg.items()}
