# Channel rules and where each one is enforced

These rules are permanent. Each one is either an automatic gate (the episode stops and never
reaches review), a hard-coded behaviour, or a box on the owner's review checklist. Most have a
test in `tests/test_rules.py` that breaks the rule on purpose and expects the gate to fail.

## Strict negative constraints

| # | Rule | How it's enforced |
|---|---|---|
| N1 | Zero reused or scraped content | Stock is limited to Wikimedia Commons CC0/public-domain (Pexels optional), checked by licence; no downloader for YouTube/TV/news exists in the code (test); render gate rejects any asset without an approved licence; review checklist |
| N2 | Zero undisclosed synthetic media | `synthetic_content_disclosure: true` and `containsSyntheticMedia: true` in every metadata payload; publish refuses if either is off; description starts with the AI disclosure; on-screen label for the first 6 s and the end bridge; label on every Short |
| N3 | Zero repetitive templates | Trigram similarity vs every past script; shared 6-word sequences with past scripts and EP.6's signature lines; look-alike openings; duplicate lines; the writer is shown all past openings/theses to avoid; uniqueness gate on thumbnails (perceptual hash), titles and sampled video frames vs everything published |
| N4 | Zero fabricated facts | Separate fact-check pass on every line (false/uncertain claims block); species matchup must be real (range overlap); ≥5 facts with source + URL/DOI, printed in the description; owner spot-check box |
| N5 | Zero gore or cruelty | Lexicon check on every visual prompt, title and thumbnail brief; negative prompt on every image/video; owner checklist box for every frame |
| N6 | Zero robotic delivery | Sentence-length variety (stdev), breathing pauses on ≥20% of beats, delivery cue on every beat (drives voice expressiveness), no 55+ word walls; your own voice or your cloned voice only |
| N7 | Zero static visuals | Shot planner caps every shot at 6 s (3–4.5 s in the first minute); every still has a camera move; gate re-checks all shots |
| N8 | Zero intros or fluff | Banned-phrase list (welcome back, in today's video, background-history openers); survival stakes required inside 5 s |
| N9 | Zero misleading clickbait | Every animal named in a title and every animal in a thumbnail brief must appear in the narration; thumbnails are rendered from the episode's own briefs; owner box |
| N10 | Zero metadata spam | Description gate: no comma-separated keyword lines, ≤3 hashtags, no overused word; titles with tag/pipe stuffing rejected; tags only in the API tags field (max 12) |
| N11 | Never overwrite high performers | Refresh only considers CTR < 6.5% with ≥1,000 impressions, ≥28 days old, 60-day cooldown, and skips any video whose last-7-day views beat the previous 7 days; re-checked right before applying; proposals need approval by default |
| N12 | Zero spammy engagement | The pipeline has no comment, reply or pin functions at all (test) |

## Positive growth rules

| # | Rule | How it's built in |
|---|---|---|
| P1 | High-curiosity packaging | Exactly 3 distinct titles < 55 chars; 3 thumbnail briefs (predator mid-action, threat reacting, high-contrast light, 0–2 words) that complete a title rather than repeat it; all 3 go to Test & Compare |
| P2 | 15-second hook | In-medias-res cold open, stakes in 5 s, the central question asked before 0:15, ≥3 shot types |
| P3 | Open-loop architecture | Exactly 5 chapters; each of the first four ends on a twist; no gap over ~3 min without an open loop; a cut about every 4 s |
| P4 | Tier 1/2 topic selection | Backlog balanced ~50% Africa / 25% Asia / 25% Europe+global; universal theme recorded per episode |
| P5 | Shorts funnel | Two 40–50 s Shorts per episode from the two highest-tension moments, ending before the climax, with a different spoken CTA each; Related Video link set in Studio |
| P6 | Binge loop | Final ~20 s bridges into a named companion episode in the same playlist; every episode belongs to one series playlist |
| P7 | SEO and multi-region | 2-paragraph description with search terms in the first lines; titles/descriptions localised into 11 languages; dubbed tracks (de, fr, ja, ko, es) in your cloned voice |

## Owner rules from the brief
- **Your voice**: narration is your recording (auto-synced) or your cloned voice. A stock voice is never used unless you change `providers.tts`.
- **Human review before upload**: nothing reaches YouTube until you tick every box and add `approved` yourself.
- **1 long + 2 Shorts a week** (owner decision Dec 17 2026, keeps production free at EP.6 quality): Wednesday long at 03:00 SAST, Shorts Thu 20:00 SAST and Sun 01:00 SAST (times from the channel's own subscriber activity, Dec 17 2026).

## YouTube AI and automation safety guidelines (permanent, Dec 16 2026)
Rules Y1-Y8 and how each is enforced: see [YOUTUBE_POLICY.md](YOUTUBE_POLICY.md). A weekly policy watch flags YouTube policy changes and proposes updates; the owner approves every change.

## World-class studio standard (permanent, owner rule Dec 17 2026)
Every production must meet world-class studio production standards. Enforced by: studio voice chain (voicefx.py) to -14 LUFS with ducking; render gate (duration, loudness, licences); no placeholder or missing visuals allowed in a package sent for review (fallbacks are listed in the review issue and must be zero to approve); 1080p output; per-shot AI checks in the human review checklist. A draft that falls short is fixed or re-rendered, never published.

## Strictly video footage (permanent, owner rule Dec 17 2026)
Every shot is AI-generated video. Still images, stock photos, Ken Burns moves on stills and placeholders are forbidden. `policy.video_only: true` makes every planned shot a video clip, the GPU worker skips its stills stage, and the video-only gate blocks any package (and any preview) containing a non-video shot. Thumbnails are images by nature and are not footage.


## Production method (owner rule, Dec 17 2026, permanent)

- **Titles** scored 98/100 or higher, **thumbnails** 98/100 or higher, **description and tags** 100/100, on the fixed
  rubrics in `pipeline/scoring.py`. Items below the bar are rewritten/regenerated; any still below is flagged in review.
- **Scripts** follow the channel's own style and format, and are engineered for **60% average view percentage**:
  an AI retention audit finds weak beats and rewrites them; a script predicted below 60% does not pass.
- **Every scene is made scene by scene: clean AI still -> image-to-video** (Cloudflare FLUX first frame,
  Wan 2.2 I2V on Hugging Face ZeroGPU; Kaggle joins once its I2V model is verified). Stills are never footage.
- **Visuals exactly in sync with the narration**: every clip must show the animal its beat names (subject check)
  and is cut to its beat's real timing; no flawed scene (photoreal >= 0.85, anatomy/smear check) and no
  irrelevant scene.
- **Clear voice**: owner's cloned voice with the studio clean-up chain.
- **No Google Drive, no Pexels/Pixabay or any stock**: `providers.stock: []`; every scene is AI generated.
- Scores are internal AI rubric scores that steer quality; they do not guarantee YouTube CTR or retention.

## No sloppy footage, ever (owner rule, Dec 18 2026, permanent, non-negotiable)

- Badly made, unpresentable or sloppy AI footage is **rejected and prohibited**: wrong or merged anatomy, CGI/plastic or
  oversaturated look, cartoon style, smears, or a scene that does not match the narration.
- It is never used in an episode, a Short, a thumbnail, a preview **or any sample shown to the owner**.
- Every first frame and clip passes the reviewer-grade vision check (`pipeline/vision.py`); if no reviewer can run, the
  clip is rejected (fail-closed). If too few clips pass, the episode waits instead of shipping weaker footage.
- The EP.7 sample clips of Dec 18 (crocodile with merged heads, orange CGI-looking lioness) are rejected examples.
