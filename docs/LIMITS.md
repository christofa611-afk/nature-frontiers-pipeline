# Honest limits

## No pipeline can guarantee clicks, 75% retention, 8,000 hours or 10,000 daily views
The pipeline engineers for them and measures them weekly (docs/KPI.md). It can't make anyone click
or keep watching. For context, in December 2026 the channel has about 430 subscribers and recent
long videos get roughly 200 to 1,300 views each. At 2,000 views per video and ~60% retention, 32
episodes reach about 8,000 hours; that's 2 to 10 times today's views per video. 75% average viewed on
a 13-minute video is rare even for top channels; 45 to 60% is a strong result.

## "Free" and "photorealistic" pull against each other
| Part | Free tool | Where it falls short |
|---|---|---|
| AI video | Wan 2.1 1.3B on Kaggle's free GPU (~30 h/week) | ~5 s clips at 480p, upscaled. Animal anatomy can warp. The free quota gives roughly 20–25 hero clips per episode, not 13 minutes of motion. Most of each episode is AI stills with camera moves. |
| AI stills | SDXL base 1.0 + SDXL-Lightning 4-step on Kaggle (ungated, Open RAIL++; FLUX.1-schnell needs a Hugging Face login) | Good photorealism, but the same lioness can look different between shots. Prompts carry a fixed character description to limit this. |
| Voice clone | Chatterbox (MIT) on Kaggle | Close to your voice, sometimes with odd emphasis. Your own recordings will always sound better. Output carries an inaudible watermark. |
| Script/fact-check | Gemini free tier | Rate-limited, and it can still be wrong. The fact-check pass catches a lot, not everything: your spot-check box stays. |
| Stock | Wikimedia CC0/PD | Few high-quality wildlife clips; mostly stills. |
| Music/SFX | Freesound CC0 + your YouTube Audio Library downloads in `assets/` | CC0 music quality varies. |

**The realistic upgrade path** if quality isn't good enough: a paid video model for the 20–30 hero
shots per episode (the code has a ComfyUI hook for your own GPU or a rented one), or licensed
stock (Storyblocks/Envato) for establishing shots.

## Not possible through YouTube's public API (done in Studio, listed on every review issue)
- Test & Compare (3 thumbnails/titles): Studio, desktop only.
- Related Video link on Shorts.
- End screens (import from the previous video takes ~10 s).
- Multi-language audio tracks: upload the dubbed files the pipeline makes.
- Pinning playlists/sections on the channel homepage.

## Other limits
- GitHub Actions minutes: a private repo gets 2,000 free minutes a month; each episode uses about
  60–120 runner minutes (most time is spent waiting on Kaggle). A public repo has unlimited minutes
  but would expose your voice sample, so keep it private.
- The Kaggle worker and the voice cloning were written against the libraries' documented APIs but
  haven't been run on a GPU yet. Expect a tuning pass on the first real run.
- Impressions CTR comes from the YouTube Reporting API reach report, which needs a day or two after
  first setup. Column names are verified on the first run; a Studio CSV export works as a fallback
  (NF_CTR_CSV).
