# Setup (about 45 minutes, once)

Everything below uses free accounts. Keep the repository **private** (it holds your voice sample).

## 1. Secrets (repo > Settings > Secrets and variables > Actions)
| Secret | Where to get it |
|---|---|
| `GEMINI_API_KEY` | aistudio.google.com > Get API key (free tier) |
| `KAGGLE_USERNAME`, `KAGGLE_KEY` | kaggle.com > Settings > API > Create new token (verify your phone to unlock GPUs) |
| `FREESOUND_API_KEY` | freesound.org/apiv2/apply |
| `YT_CLIENT_ID`, `YT_CLIENT_SECRET` | console.cloud.google.com: new project, enable *YouTube Data API v3*, *YouTube Analytics API* and *YouTube Reporting API*; OAuth consent screen (External, add yourself as test user, then publish it so tokens don't expire after 7 days); Credentials > OAuth client ID > Desktop app |
| `YT_REFRESH_TOKEN` | on your own computer: `pip install -r requirements.txt && python -m pipeline.cli auth --client-secrets client_secret.json` |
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
