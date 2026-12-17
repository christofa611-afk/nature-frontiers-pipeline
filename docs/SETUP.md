# Setup (about 45 minutes, once)

Everything below uses free accounts. Keep the repository **private** (it holds your voice sample).

## 1. Secrets (repo > Settings > Secrets and variables > Actions)
| Secret | Where to get it |
|---|---|
| `GEMINI_API_KEY` | aistudio.google.com > Get API key (free tier) |
| `KAGGLE_USERNAME`, `KAGGLE_KEY` | kaggle.com > Settings > API > Create new token (verify your phone to unlock GPUs) |
| `FREESOUND_API_KEY` | freesound.org/apiv2/apply |
| `YT_CLIENT_ID`, `YT_CLIENT_SECRET` | console.cloud.google.com: new project, enable *YouTube Data API v3*, *YouTube Analytics API* and *YouTube Reporting API*; OAuth consent screen (External, add yourself as test user, then publish it so tokens don't expire after 7 days); Credentials > OAuth client ID > Desktop app |
| `YT_REFRESH_TOKEN` | browser only, no downloads: see *YouTube token in the browser* below (or on a computer: `python -m pipeline.cli auth --client-secrets client_secret.json`) |
| `PEXELS_API_KEY` (optional) | pexels.com/api, only if you add `pexels` to `providers.stock` |

Variables (not secrets): `NF_ENABLED=true` turns on scheduled production once your secrets are in; `NF_VOICE_MODE`: `clone` (default) or `record`.

## 2. Your voice
- **Clone** (default): put 30 seconds to 3 minutes of clean speech as `assets/voice/reference.wav` (quiet room,
  no music, your normal narration energy). Used for English and all dubs.
- **Record**: set `NF_VOICE_MODE=record`. Each episode opens a *[Record]* issue with the script and
  delivery marks. Upload your take(s) to `voice/inbox/<episode_id>/` and production resumes.
- You can always override a cloned episode by uploading a recording and re-running *produce*.

## 3. Labels
Create labels `review`, `approved`, `changes-requested`, `record`, `refresh`.

## 4. First runs
1. Actions > produce > Run workflow. Watch the log; the first GPU run may need batch-size tuning
   in `workers/kaggle_gpu_worker.py`.
2. Open the review issue, watch the draft release video, tick every box, add `approved`.
3. In Studio: Test & Compare thumbnails, end screen, Shorts' Related Video, dubbed audio.
4. `python -m pipeline.cli playlists` (or let publish create them) and pin the series playlists on
   the channel homepage (Customise channel > Layout).

## Local dry run (no accounts needed)
```
NF_DRY_RUN=1 python -m pipeline.cli produce --skip-dubs
pytest -q
```

## Free extra clips: Cloudflare + Hugging Face ZeroGPU (added Dec 17 2026)

Each day the produce run first makes up to ~5 free clips: a Cloudflare Workers AI still (FLUX.1-schnell) is the
first frame, and a public Hugging Face ZeroGPU Space (Wan 2.2 image-to-video) turns it into real AI motion.
Stills are never used as footage. Every frame and clip passes the photoreal/subject check. Kaggle fills the rest.

Repository secrets (Settings > Secrets and variables > Actions):

| Secret | Where to get it |
|---|---|
| `CLOUDFLARE_ACCOUNT_ID` | dash.cloudflare.com > any page, right sidebar "Account ID" (free account) |
| `CLOUDFLARE_API_TOKEN` | dash.cloudflare.com > My Profile > API Tokens > Create Token > "Workers AI" template (add "Workers Scripts: Edit" if you want the nf-brain Worker deployed) |
| `HF_TOKEN` | huggingface.co > Settings > Access Tokens > New token, type **Read** (free account) |
| `NF_WORKER_KEY` | optional: any long random password you make up; protects the nf-brain Worker |

Then run **Actions > zerogpu-test** once: it makes one test clip and attaches it to the run.
Optional: **Actions > deploy-worker** deploys the nf-brain Worker (MCP endpoint `/mcp`, still endpoint `/still`).


## YouTube token in the browser (no downloads)

1. console.cloud.google.com > APIs & Services > Credentials > Create credentials > OAuth client ID > **Web application**.
   Under *Authorised redirect URIs* add `https://developers.google.com/oauthplayground`. Save the client ID and secret
   as the `YT_CLIENT_ID` and `YT_CLIENT_SECRET` secrets.
2. Open https://developers.google.com/oauthplayground, click the gear (top right), tick *Use your own OAuth credentials*,
   paste the client ID and secret.
3. In *Step 1*, paste these three scopes into the box and click *Authorize APIs*, then sign in with the channel's
   Google account and allow:
   `https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.force-ssl https://www.googleapis.com/auth/yt-analytics.readonly`
4. *Step 2* > *Exchange authorization code for tokens*. Copy the **Refresh token** into the `YT_REFRESH_TOKEN` secret.
   (Publish the consent screen to "In production" first, or the token expires after 7 days.)


## Cloudflare R2 storage (optional, free up to 10 GB)

Keeps clips, voice lines and renders between the daily runs, uploading only new files.
1. dash.cloudflare.com > Storage & databases > R2 > complete the R2 sign-up (Cloudflare may ask for a payment
   method even though usage under the free allowance costs nothing). Create a bucket named `nf-media`.
2. R2 > Manage API tokens > Create API token > permission **Object Read & Write**, bucket `nf-media`.
3. Add the shown *Access Key ID* and *Secret Access Key* as the `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY` secrets.
4. Run **Actions > cloudflare-check**.

Without R2 the pipeline keeps using the private draft-release checkpoints, which also cost nothing.
