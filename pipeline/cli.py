"""Command line entry point used by the GitHub workflows.

  python -m pipeline.cli produce [--episode ID]       script -> voice -> visuals -> audio -> edit -> gates -> review
  python -m pipeline.cli publish --episode ID         upload after approval (private + publishAt, AI flag on)
  python -m pipeline.cli refresh                      monthly CTR-gated metadata refresh
  python -m pipeline.cli kpi                          weekly KPI report -> docs/KPI.md
  python -m pipeline.cli playlists                    create/sync the series playlists
  python -m pipeline.cli auth --client-secrets F      one-time OAuth on your own computer
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import config


def _save(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=1, default=str))


def produce(args) -> int:
    from . import (assemble, audio, dubbing, planner, quality, review, schedule, seo, shorts, thumbnails, tts,
                   uniqueness, visuals)
    from .script import estimate_timings, write_script

    plan = planner.next_episode()
    if not args.episode and not args.redo:
        # resume an unfinished episode (script passed, not yet packaged) instead of starting a new date's id
        open_eps = sorted(p.parent.name for p in (config.STATE_DIR / "episodes").glob("*/script_passed.json")
                          if not (p.parent / "metadata.json").exists())
        if open_eps:
            args.episode = open_eps[-1]
            os.environ["NF_PREVIEW_SECONDS"] = "0"   # the preview was made on the episode's first run
            print(f"  resuming unfinished episode {args.episode}", flush=True)
        elif os.environ.get("NF_SCHEDULED") == "1":
            day = config.channel()["schedule"].get("new_episode_weekday", "thursday")
            if dt.date.today().strftime("%A").lower() != day:
                print(f"  nothing to resume; a new episode starts on {day}", flush=True)
                return 0
    ep = config.EpisodePaths(args.episode or plan["episode_id"])
    plan["episode_id"] = ep.episode_id
    print(f"== producing {ep.episode_id}: {plan['idea']}")

    # 1. Script (with repair loop against the gates)
    script_path = ep.build / "script.json"
    passed_copy = ep.state / "script_passed.json"
    if not script_path.exists() and passed_copy.exists() and not args.redo:
        script_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(passed_copy, script_path)
        print("  re-using the script that passed all gates in an earlier run", flush=True)
    if script_path.exists() and not args.redo:
        script = json.loads(script_path.read_text())
        if script.get("dry_run") and not config.dry_run():
            print("  ignoring a dry-run script", flush=True)
            script = write_script(plan)
    else:
        from .script import resume_failed
        script = (None if args.redo else resume_failed(ep.state / "script_failed.json")) or write_script(plan)
    _save(script_path, script)
    if not script["quality"]["passed"]:
        print("SCRIPT GATE FAILED:\n- " + "\n- ".join(script["quality"]["errors"]))
        ep.state.mkdir(parents=True, exist_ok=True)
        shutil.copy(script_path, ep.state / "script_failed.json")  # kept for diagnosis; next run writes afresh
        return 2

    # Owner rule (Dec 17 2026): every script engineered for >= 60% average view percentage, non-negotiable.
    from . import scoring
    if not script.get("retention_audit") and not config.dry_run():
        from .checkpoint import stage
        stage("retention engineering")
        scoring.engineer_retention(script)
        _save(script_path, script)
    ra = script.get("retention_audit") or {}
    if not config.dry_run() and float(ra.get("predicted_avd_percent") or 0) < ra.get("bar", 60):
        print(f"RETENTION GATE FAILED: predicted {ra.get('predicted_avd_percent')}% < {ra.get('bar', 60)}%")
        ep.state.mkdir(parents=True, exist_ok=True)
        shutil.copy(script_path, ep.state / "script_failed.json")
        passed_copy.unlink(missing_ok=True)
        return 2

    ep.state.mkdir(parents=True, exist_ok=True)
    shutil.copy(script_path, passed_copy)  # survives a later failure (state/ is committed)

    # 2. Narration in the owner's voice -> real timings
    from . import checkpoint
    checkpoint.stage("voice")
    checkpoint.restore(ep.episode_id, "voice", ep.build)
    for bid in script.pop("_changed_beats", []):   # retention rewrites: re-voice those beats
        for f in ep.sub("voice").glob(f"{bid}*.wav"):
            f.unlink()
    _save(script_path, script)
    shutil.copy(script_path, passed_copy)
    pv = int(os.environ.get("NF_PREVIEW_SECONDS", "0") or 0)
    if pv > 0 and tts.voice_mode() != "record" and not (ep.build / f"PREVIEW_{ep.episode_id}.mp4").exists():
        checkpoint.stage("early preview")
        _early_preview(script, ep, pv)
        checkpoint.save(ep.episode_id, "voice", ep.sub("voice"))
        checkpoint.stage("voice (full)")
    try:
        tts.narrate_script(script, ep.sub("voice"))
        checkpoint.save(ep.episode_id, "voice", ep.sub("voice"))
    except tts.VoiceMissing as exc:
        if tts.voice_mode() != "record":
            print(f"VOICE MISSING: {exc}")
            return 2
        (ep.build / "script.md").write_text(review.script_markdown(script))
        shutil.copy(script_path, ep.state / "script.json")
        if os.environ.get("GITHUB_TOKEN") and not config.dry_run():
            review.open_record_issue(ep.episode_id, script)
        print(f"AWAITING VOICE: {exc}")
        return 0
    estimate_timings(script)
    rt = script["runtime_seconds"]
    lo, hi = (m * 60 for m in config.channel()["long_form"]["target_minutes"])
    if not lo <= rt <= hi:
        print(f"RUNTIME GATE FAILED after TTS: {rt / 60:.1f} min")
        return 2

    # 3. Visuals
    checkpoint.stage("visuals")
    checkpoint.restore(ep.episode_id, "visuals", ep.build)
    shots = visuals.plan_shots(script)
    thumb_shots = [{"id": f"thumbsrc_{i}", "beat": "thumb", "start": 0, "dur": 1, "kind": "image", "prompt": pr,
                    "negative": visuals.NEGATIVE, "species": script.get("species", [])}
                   for i, pr in enumerate(thumbnails.concept_prompts(script))]
    errs = quality.check_shots(shots + thumb_shots)
    if errs:
        print("SHOT GATE FAILED:\n- " + "\n- ".join(errs[:20]))
        return 2
    allshots, licenses = visuals.source_all(script, shots + thumb_shots, ep.sub("visuals"))
    shots = [s for s in allshots if s["beat"] != "thumb"]
    thumb_shots = [s for s in allshots if s["beat"] == "thumb"]
    missing = [s["id"] for s in shots if s.get("missing")]
    if missing and os.environ.get("NF_INCREMENTAL", "1") == "1" and not config.dry_run():
        # Free GPU time is rationed per day/week: keep what was made and continue on the next daily run.
        checkpoint.save(ep.episode_id, "visuals", ep.sub("visuals"))
        print(f"VISUALS IN PROGRESS: {len(shots) - len(missing)}/{len(shots)} clips done; "
              f"continuing on the next run", flush=True)
        return 0
    vo = quality.check_video_only(shots) + quality.check_photoreal(shots) + quality.check_image_to_video(shots)
    if vo and not config.dry_run():
        print("VIDEO-ONLY / PHOTOREAL GATE FAILED:\n- " + "\n- ".join(vo))
        return 2
    dup = uniqueness.shots_unique(shots)
    if dup and not config.dry_run():
        print("SHOT UNIQUENESS FAILED:\n- " + "\n- ".join(dup))
        return 2
    _save(ep.build / "shots.json", shots)

    checkpoint.save(ep.episode_id, "visuals", ep.sub("visuals"))
    # 4. Audio layering
    checkpoint.stage("audio + render")
    stems = audio.build_stems(script, shots, ep.sub("audio"))
    mix = audio.mixdown(stems, ep.sub("audio") / "mix_en.wav")

    # 5. Edit + on-screen AI disclosure
    timeline = assemble.render_timeline(script, shots, ep.sub("edit"), label=config.channel()["policy"]["onscreen_label"])
    final = assemble.mux(timeline, mix, ep.build / "final.mp4")
    srt = assemble.captions(script, ep.build / "captions_en.srt")
    render = quality.check_render(final, rt, licenses)
    if not render["passed"]:
        print("RENDER GATE FAILED:\n- " + "\n- ".join(render["errors"]))
        return 2

    # 6. Thumbnails: 3 briefs from the script (predator mid-action, threat reacting, high-contrast light)
    # 7. SEO: owner bar titles >= 98/100, description + tags 100/100, thumbnails >= 98/100 (AI rubric scores)
    titles, title_scores = scoring.best_titles(script)
    script["titles"] = titles
    meta = seo.build(script)
    meta["description"], meta["tags"], desc_score = scoring.polish_description(meta["description"], meta["tags"], script)
    derrs = quality.check_description(meta["description"], seo.search_terms(script))
    if derrs:
        print("DESCRIPTION GATE FAILED:\n- " + "\n- ".join(derrs))
        return 2
    thumbs = thumbnails.make_variants(script, [Path(s["file"]) for s in thumb_shots], ep.sub("thumbs"))
    thumb_scores = [scoring.score_thumbnail(p, meta["title"]) for p in thumbs]
    from .visuals import zerogpu
    for rnd in range(2):   # regenerate weak thumbnail sources with a fresh AI still
        weak = [i for i, sc in enumerate(thumb_scores) if 0 <= float(sc.get("score", 0)) < 98]
        if not weak or not zerogpu.cf_available():
            break
        for i in weak:
            zerogpu.still(thumb_shots[i]["prompt"] + f". {thumb_scores[i].get('fix', '')}", 1000 * (rnd + 1) + i,
                          Path(thumb_shots[i]["file"]), tier="phoenix")
        thumbs = thumbnails.make_variants(script, [Path(s["file"]) for s in thumb_shots], ep.sub("thumbs"))
        thumb_scores = [scoring.score_thumbnail(p, meta["title"]) for p in thumbs]
    meta["quality_scores"] = {
        "titles": [{"title": v["item"], "score": v.get("score")} for v in title_scores[:5]],
        "description": desc_score.get("score"), "thumbnails": [sc.get("score") for sc in thumb_scores],
        "predicted_retention_percent": (script.get("retention_audit") or {}).get("predicted_avd_percent"),
        "note": "internal AI rubric scores, not YouTube numbers"}
    print(f"QUALITY SCORES: {json.dumps(meta['quality_scores'])}", flush=True)
    short_list = shorts.make_all(script, final, ep.sub("shorts"), lambda text, path: tts.synth(text, path, "en", "urgent"))
    if not all(s["passed"] for s in short_list):
        print(f"SHORTS GATE FAILED: durations {[s['duration'] for s in short_list]}")
        return 2
    short_metas = [seo.short_metadata(script, meta["title"], i + 1) for i in range(len(short_list))]
    dubs = {} if args.skip_dubs else dubbing.dub_all(script, stems, ep.sub("dubs"))

    # 8. Uniqueness vs everything published before
    uniq = uniqueness.check(ep.episode_id, thumbs, final, meta["test_titles"])
    if not uniq["passed"]:
        print("UNIQUENESS GATE FAILED:\n- " + "\n- ".join(uniq["errors"]))
        return 2

    # 9. Review package
    slot = schedule.next_free("long")
    short_slot = schedule.short_slot_after(slot)
    short = {"files": [s["file"] for s in short_list]}
    fallbacks = sorted({f"{n['kind']}:{n['name']}" for n in stems["notes"] if "fallback" in n["license"]} |
                       {s["id"] for s in shots if s.get("missing")})
    summary = {"title": meta["title"], "test_titles": meta["test_titles"], "series_title": script["series_title"],
               "episode_number": script["episode_number"], "runtime_seconds": rt, "slot": slot.isoformat(),
               "short_slot": short_slot.isoformat(), "quality": script["quality"], "render": render,
               "fallbacks": ", ".join(fallbacks[:20]), "dubs": dubs,
               "quality_scores": meta.get("quality_scores")}
    _save(ep.build / "metadata.json", {"long": meta, "shorts": short_metas, "short_cuts": short_list,
                                       "summary": summary, "uniqueness": uniq["fingerprint"]})
    (ep.build / "script.md").write_text(review.script_markdown(script))
    _save(script_path, script)

    # persist small state (script for originality checks); media stay in the release
    shutil.copy(script_path, ep.state / "script.json")
    shutil.copy(ep.build / "metadata.json", ep.state / "metadata.json")

    if os.environ.get("GITHUB_TOKEN") and not config.dry_run():
        files = [final, *[Path(f) for f in short["files"]], srt, ep.build / "script.md", ep.build / "metadata.json",
                 ep.sub("thumbs") / "thumbs_contact_sheet.jpg", *thumbs,
                 *[Path(p) for p in dubs.values() if not str(p).startswith("FAILED")]]
        rel = review.create_release(ep.episode_id, files)
        url = review.open_issue(ep.episode_id, summary, rel["html_url"])
        print(f"review issue: {url}")
    else:
        print(f"review package (local): {review.write_local(ep.build, summary)}")
    return 0


def _early_preview(script, ep, seconds) -> None:
    """Voices and renders only the opening `seconds`, before the long full narration and visuals."""
    import copy
    from . import tts, visuals
    from .script import estimate_timings, iter_beats
    old_q = os.environ.get("NF_KAGGLE_QUEUE_MAX_MIN")
    os.environ["NF_KAGGLE_QUEUE_MAX_MIN"] = os.environ.get("NF_PREVIEW_QUEUE_MAX_MIN", "15")
    try:
        s = copy.deepcopy(script)
        estimate_timings(s)
        keep = {b["id"] for _, _, b in iter_beats(s) if b["start"] < seconds}
        for ch in s["chapters"]:
            ch["beats"] = [b for b in ch["beats"] if b["id"] in keep]
        s["chapters"] = [ch for ch in s["chapters"] if ch["beats"]]
        beats = [b for _, _, b in iter_beats(s)]
        paths = tts.synth_batch([{"id": b["id"], "text": b["narration"], "delivery": b.get("delivery", "warm")}
                                 for b in beats], ep.sub("voice"))
        for b in beats:
            b["tts_dur"], b["audio"] = round(tts.duration(paths[b["id"]]), 3), str(paths[b["id"]])
        sil = ep.sub("preview") / "silence.wav"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                        "-t", "0.5", str(sil)], check=True)
        s["end_tease"] = {"narration": "", "audio": str(sil), "tts_dur": 0.5, "delivery": "warm"}
        estimate_timings(s)
        s["runtime_seconds"] = round(s["end_tease"]["start"] + 1.0, 1)
        shots = visuals.plan_shots(s)
        shots, _ = visuals.source_all(s, shots, ep.sub("preview_visuals"), max_video=len(shots))
        if quality.check_video_only(shots) and not config.dry_run():
            print("preview skipped: not every shot is video yet (video-only rule)", flush=True)
            return
        _preview(s, shots, ep, s["runtime_seconds"])
    except Exception as exc:  # noqa: BLE001  the preview must never stop the real episode
        print(f"early preview failed: {type(exc).__name__}: {exc}", flush=True)
    finally:
        if old_q is None:
            os.environ.pop("NF_KAGGLE_QUEUE_MAX_MIN", None)
        else:
            os.environ["NF_KAGGLE_QUEUE_MAX_MIN"] = old_q


def _preview(script, shots, ep, seconds) -> None:
    """Renders the opening `seconds` (voice, music, sfx, AI label) and puts it on a draft release."""
    from . import assemble, audio, review
    try:
        d = ep.sub("preview")
        stems = audio.build_stems(script, shots, d / "audio")
        mix = audio.mixdown(stems, d / "mix.wav")
        tl = assemble.render_timeline(script, shots, d / "edit", label=config.channel()["policy"]["onscreen_label"])
        out = ep.build / f"PREVIEW_{ep.episode_id}.mp4"
        subprocess.run(["ffmpeg", "-y", "-i", str(tl), "-i", str(mix), "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                        "-c:a", "aac", "-b:a", "192k", "-t", str(seconds), "-shortest", "-movflags", "+faststart",
                        str(out)], check=True, capture_output=True)
        (ep.build / "script.md").write_text(review.script_markdown(script))
        if os.environ.get("GITHUB_TOKEN") and not config.dry_run():
            rel = review.create_release(f"preview-{ep.episode_id}", [out, ep.build / "script.md",
                                                                    ep.build / "script.json"])
            print(f"PREVIEW READY: {rel['html_url']}", flush=True)
        else:
            print(f"PREVIEW READY: {out}", flush=True)
    except Exception as exc:  # noqa: BLE001  the preview must never stop the real episode
        print(f"preview failed: {type(exc).__name__}: {exc}", flush=True)


def publish(args) -> int:
    from . import schedule, uniqueness, youtube

    ep = config.EpisodePaths(args.episode)
    d = Path(args.assets or ep.build)
    meta = json.loads((d / "metadata.json").read_text())
    for m in [meta["long"], *meta["shorts"]]:
        if m.get("synthetic_content_disclosure") is not True or not m.get("contains_synthetic_media"):
            print("refusing: synthetic_content_disclosure must be TRUE on every upload (N2)")
            return 2
    series_id = json.loads((ep.state / "script.json").read_text())["series"]
    s_cfg = next(s for s in config.series()["series"] if s["id"] == series_id)
    slot = schedule.next_free("long")
    vid = youtube.upload(d / "final.mp4", meta["long"], slot)
    youtube.set_thumbnail(vid, d / "thumb_A.jpg")
    youtube.add_captions(vid, d / "captions_en.srt", "en", "English")
    pl = youtube.ensure_playlist(s_cfg["playlist_title"], s_cfg["playlist_description"])
    youtube.add_to_playlist(pl, vid)
    schedule.book(slot)

    short_ids, short_slots = [], []
    after = slot
    for i, sm in enumerate(meta["shorts"]):
        st = schedule.short_slot_after(after)
        sm = dict(sm)
        sm["description"] = sm["description"].replace("(linked above)", f"https://youtu.be/{vid}")
        short_ids.append(youtube.upload(d / f"short_{i + 1}.mp4", sm, st))
        schedule.book(st)
        short_slots.append(st.isoformat())
        after = st
    uniqueness.record(ep.episode_id, meta["uniqueness"])
    _save(ep.state / "published.json", {"video_id": vid, "short_ids": short_ids, "publish_at": slot.isoformat(),
                                        "short_publish_at": short_slots, "playlist": pl})
    print(json.dumps({"video": vid, "shorts": short_ids, "slot": slot.isoformat(), "short_slots": short_slots}))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="pipeline")
    sub = p.add_subparsers(dest="cmd", required=True)
    pr = sub.add_parser("produce")
    pr.add_argument("--episode")
    pr.add_argument("--redo", action="store_true")
    pr.add_argument("--skip-dubs", action="store_true")
    pu = sub.add_parser("publish")
    pu.add_argument("--episode", required=True)
    pu.add_argument("--assets")
    sub.add_parser("refresh")
    sub.add_parser("kpi")
    sub.add_parser("playlists")
    au = sub.add_parser("auth")
    au.add_argument("--client-secrets", required=True)
    a = p.parse_args(argv)

    if a.cmd == "produce":
        return produce(a)
    if a.cmd == "publish":
        return publish(a)
    if a.cmd == "refresh":
        from . import refresh
        props = refresh.run()
        (config.BUILD_DIR).mkdir(exist_ok=True, parents=True)
        _save(config.BUILD_DIR / "refresh.json", props)
        print(json.dumps(props, indent=1))
        return 0
    if a.cmd == "kpi":
        from . import kpi
        (config.ROOT / "docs" / "KPI.md").write_text(kpi.report())
        return 0
    if a.cmd == "playlists":
        from . import youtube
        for s in config.series()["series"]:
            print(s["playlist_title"], youtube.ensure_playlist(s["playlist_title"], s["playlist_description"]))
        return 0
    if a.cmd == "auth":
        from . import youtube
        print("Store this as the YT_REFRESH_TOKEN secret:\n" + youtube.authorize_interactive(a.client_secrets))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
