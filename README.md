# Nature Frontiers production pipeline

Automates [Nature Frontiers](https://www.youtube.com/@NatureFrontiers-life): 12–15 minute wildlife
documentaries in the style of *Lion vs Crocodile Files EP. 6*, two Shorts per episode, SEO in 12
languages, dubbed audio, playlists, scheduling, a monthly CTR-gated refresh and weekly KPIs, using
free tools, with your voice, and with a human approval gate before anything is uploaded.

```
 backlog ─▶ script (5 chapters, fact-check, repair loop) ─▶ GATES ─▶ your voice (recording or clone)
   ─▶ shot plan (≤6 s cuts) ─▶ AI stills/clips on Kaggle GPU + CC0 stock ─▶ GATES
   ─▶ audio layering (narration · ambience · tension beds · SFX on cuts, −14 LUFS)
   ─▶ edit + on-screen AI label ─▶ 3 thumbnails ─▶ 2 Shorts ─▶ SEO + 11 localisations ─▶ dubs
   ─▶ UNIQUENESS GATE (vs everything published) ─▶ draft release + review issue
   ─▶ you watch, tick every box, add `approved` ─▶ upload private + scheduled, AI flag on, playlist
```

| Workflow | When | What |
|---|---|---|
| `produce` | Sun + Wed 06:00 UTC, or manual | Builds the next episode and opens a review issue. Never uploads. |
| `publish` | When you add `approved` | Checks it was you and every box is ticked, uploads + schedules long video and both Shorts |
| `refresh` | 1st of each month | Proposes new titles only for videos under 6.5% CTR that aren't rising |
| `kpi` | Mondays | Updates `docs/KPI.md` |
| `ci` | Every push | Runs the rule tests |

Read first: [docs/RULES.md](docs/RULES.md) (every rule and its gate), [docs/LIMITS.md](docs/LIMITS.md)
(what free tools can't do), [docs/SETUP.md](docs/SETUP.md), [docs/STRATEGY.md](docs/STRATEGY.md).

Config lives in `config/`: `channel.yaml` (schedule, gates, markets, providers), `series.yaml`
(playlists + episode backlog), `style_bible.md` (voice and structure), `gore_lexicon.txt`.
