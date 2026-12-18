"""Every owner rule that can be measured has a test that breaks it on purpose and expects the gate to fail.
Rule ids match docs/RULES.md."""
import copy
import os
import re
from pathlib import Path

import pytest

os.environ["NF_DRY_RUN"] = "1"

from pipeline import config, quality, schedule  # noqa: E402
from pipeline import planner, script as S  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def good(tmp_path_factory):
    config.STATE_DIR = tmp_path_factory.mktemp("state")
    plan = planner.next_episode()
    sc = S.write_script(plan)
    assert sc["quality"]["passed"], sc["quality"]["errors"]
    return sc


def errs(sc):
    return " | ".join(quality.check_script(copy.deepcopy(sc))["errors"])


def mutate(sc, fn):
    s = copy.deepcopy(sc)
    fn(s)
    return errs(s)


def test_valid_script_passes(good):
    assert errs(good) == ""


def test_N2_disclosure_always_on(good, monkeypatch):
    pol = dict(config.channel()["policy"], altered_or_synthetic=False)
    monkeypatch.setitem(config.channel(), "policy", pol)
    assert "(N2)" in errs(good)


def test_N2_metadata_payload_flag():
    from pipeline import seo
    src = (ROOT / "pipeline" / "seo.py").read_text()
    assert src.count('"synthetic_content_disclosure": True') >= 2
    assert "synthetic_content_disclosure must be TRUE" in (ROOT / "pipeline" / "cli.py").read_text()


def test_N3_reused_reference_line(good):
    e = mutate(good, lambda s: s["chapters"][2]["beats"][0].update(
        narration="Safe bank. Safe drink. Case closed. Except it isn't."))
    assert "(N3)" in e


def test_N3_lookalike_opening(good):
    e = mutate(good, lambda s: s["chapters"][0]["beats"][0].update(narration="Two banks. One lioness. Only one kills."))
    assert "(N3)" in e


def test_N4_factcheck_false_claim(good):
    e = mutate(good, lambda s: s.update(factcheck={"matchup_real": True, "issues": [
        {"beat": "b010", "claim": "crocodiles can run 60 km/h", "verdict": "false", "fix": "remove"}]}))
    assert "(N4)" in e


def test_N4_fake_matchup(good):
    e = mutate(good, lambda s: s.update(factcheck={"matchup_real": False, "matchup_note": "ranges never overlap", "issues": []}))
    assert "matchup is not real" in e


def test_N4_facts_need_urls(good):
    e = mutate(good, lambda s: [f.pop("url") for f in s["facts"]])
    assert "no source URL" in e


def test_N5_gore_in_visual(good):
    e = mutate(good, lambda s: s["chapters"][3]["beats"][2].update(visual="crocodile with bloody jaws"))
    assert "(N5)" in e


def test_N6_flat_delivery(good):
    def flat(s):
        for c in s["chapters"]:
            for b in c["beats"]:
                b["narration"] = "The river was calm and wide tonight. The lioness stood near the bank."
                b["pause_after"] = 0
    assert "(N6)" in mutate(good, flat)


def test_N7_static_shot():
    shots = [{"id": "x", "beat": "b001", "dur": 9.0, "prompt": "lion"}]
    assert "(N7)" in " ".join(quality.check_shots(shots))


def test_N7_planner_never_exceeds_6s(good):
    from pipeline import visuals
    shots = visuals.plan_shots(S.estimate_timings(copy.deepcopy(good)))
    assert max(s["dur"] for s in shots if s["beat"] != "tease") <= 6.0
    assert not quality.check_shots(shots)


def test_N8_welcome_back(good):
    e = mutate(good, lambda s: s["chapters"][0]["beats"][0].update(narration="Welcome back to the channel, everyone."))
    assert "(N8" in e


def test_N9_title_promises_missing_animal(good):
    e = mutate(good, lambda s: s["titles"].__setitem__(0, "Why Tigers Avoid This River"))
    assert "(N9)" in e


def test_P1_title_length_and_count(good):
    e = mutate(good, lambda s: s["titles"].__setitem__(1, "A" * 60))
    assert "(P1)" in e
    e = mutate(good, lambda s: s["titles"].pop())
    assert "exactly 3 titles" in e


def test_P1_thumbnail_words(good):
    e = mutate(good, lambda s: s["thumbnail_concepts"][1].update(text="THE BANK LIED AGAIN"))
    assert "(P1)" in e


def test_P2_question_before_15s(good):
    e = mutate(good, lambda s: [b.update(narration=b["narration"].replace("?", ".")) for b in s["chapters"][0]["beats"]])
    assert "(P2)" in e


def test_P3_five_chapters(good):
    e = mutate(good, lambda s: s["chapters"].pop(3))
    assert "(P3)" in e


def test_P5_two_shorts(good):
    e = mutate(good, lambda s: s.update(short_ctas=["Same line.", "same line."]))
    assert "(P5)" in e


def test_P6_bridge(good):
    e = mutate(good, lambda s: s["end_tease"].update(narration="The end."))
    assert "(P6)" in e


def test_N10_description_spam():
    desc = "AI DISCLOSURE\n\nLion vs crocodile documentary.\nlion, crocodile, africa, wildlife, nature, animals, fight\n#a #b #c #d"
    e = " ".join(quality.check_description(desc, ["lion"]))
    assert "keyword list" in e and "hashtags" in e


def test_N11_refresh_never_touches_high_ctr(monkeypatch):
    from pipeline import refresh, youtube
    monkeypatch.setattr(youtube, "reach_ctr", lambda d=28: {"hi": {"impressions": 5000, "ctr": 0.07},
                                                           "lo": {"impressions": 5000, "ctr": 0.03},
                                                           "rising": {"impressions": 5000, "ctr": 0.02}})
    monkeypatch.setattr(refresh, "views_rising", lambda ids: {"rising"} & set(ids))

    class FakeVideos:
        def list(self, part, id):
            class R:
                def execute(self_inner):
                    return {"items": [{"id": v, "snippet": {"title": v, "description": "", "publishedAt": "2026-01-01T00:00:00Z"},
                                       "contentDetails": {"duration": "PT13M"}} for v in id.split(",")]}
            return R()

    class FakeYT:
        def videos(self):
            return FakeVideos()

    monkeypatch.setattr(youtube, "yt", lambda: FakeYT())
    ids = [c["video_id"] for c in refresh.candidates()]
    assert ids == ["lo"]


def test_N12_no_engagement_automation():
    code = "\n".join(p.read_text() for p in (ROOT / "pipeline").rglob("*.py"))
    assert not re.search(r"commentThreads\(\)|comments\(\)\.insert|\.reply_to_comment", code)


def test_schedule_one_long_two_shorts_a_week():
    # Owner decision Dec 17 2026: one long video a week (free GPU budget), two Shorts from it.
    cfg = config.channel()["schedule"]
    assert [s["weekday"] for s in cfg["long"]] == ["wednesday"] and len(cfg["shorts"]) == 2


def test_no_scraping_sources():
    stock = (ROOT / "pipeline" / "visuals" / "stock.py").read_text().lower()
    for banned in ("youtube.com", "yt-dlp", "youtube_dl", "netflix", "bbc", "natgeo"):
        assert banned not in stock


def test_y5_likeness_gate_blocks_real_people():
    from pipeline import quality
    shots = [{"id": "s1", "dur": 4, "beat": "b001", "prompt": "lioness at dawn, narrated by Attenborough"}]
    assert any("Y5" in e for e in quality.check_shots(shots))


def test_y8_no_headless_browser_or_scraper_in_pipeline():
    import pathlib
    src = " ".join(p.read_text() for p in pathlib.Path("pipeline").rglob("*.py")).lower()
    for bad in ("selenium", "playwright", "puppeteer", "yt_dlp", "youtube-dl", "pytube"):
        assert bad not in src


def test_y4_ymyl_terms_caught():
    from pipeline import quality
    assert quality.policy_hits("This is not financial advice", "ymyl")


def test_video_only_gate_blocks_stills():
    from pipeline import quality
    shots = [{"id": "s1", "beat": "b001", "file": "s1.mp4"}, {"id": "s2", "beat": "b002", "file": "s2.png"}]
    assert quality.check_video_only(shots)
    assert not quality.check_video_only(shots[:1])


def test_dry_run_never_writes_real_state():
    import subprocess
    import sys
    out = subprocess.run([sys.executable, "-c", "from pipeline import config; print(config.STATE_DIR)"],
                         env={**os.environ, "NF_DRY_RUN": "1"}, capture_output=True, text=True, cwd=ROOT).stdout
    assert "_dryrun_state" in out


def test_photoreal_gate_and_negatives():
    from pipeline import quality
    from pipeline.visuals import NEGATIVE
    for word in ("cartoon", "anime", "3d render", "CGI", "illustration", "painting"):
        assert word in NEGATIVE
    ok = {"id": "a", "qc": {"pass": True, "photoreal": 0.9, "subject": 0.8}}
    bad = {"id": "b", "qc": {"pass": False, "photoreal": 0.3, "subject": 0.8}}
    assert quality.check_photoreal([ok]) == []
    assert quality.check_photoreal([ok, bad])


def test_planner_only_picks_existing_pillars():
    from pipeline import config, planner
    active = {s["id"] for s in config.series()["series"] if s.get("active")}
    assert active == {"lion-vs-croc", "honey-badger-wars", "built-different"}
    assert planner.next_episode()["series"] in active


def test_zerogpu_fills_only_passing_clips(tmp_path, monkeypatch):
    import sys
    import types
    from pipeline import qc_cpu
    from pipeline.visuals import zerogpu
    fake = types.ModuleType("gradio_client")
    fake.Client = lambda *a, **k: object()
    monkeypatch.setitem(sys.modules, "gradio_client", fake)
    monkeypatch.setenv("HF_TOKEN", "test")
    from PIL import Image

    def fake_still(prompt, seed, dest, tier="klein"):
        Image.new("RGB", (64, 36)).save(dest)
        return dest

    def fake_i2v(client, image, prompt, negative, seconds, seed):
        p = tmp_path / f"out_{prompt}.mp4"
        p.write_bytes(b"mp4")
        return p
    monkeypatch.setattr(zerogpu, "still", fake_still)
    monkeypatch.setattr(zerogpu, "_i2v", fake_i2v)
    monkeypatch.setattr(qc_cpu, "score_images", lambda imgs, s: {"pass": True, "photoreal": .9, "subject": .9})
    monkeypatch.setattr(qc_cpu, "score_video",
                        lambda p, s: {"pass": "good" in s["prompt"], "photoreal": .9, "subject": .9})
    from pipeline import vision
    monkeypatch.setattr(qc_cpu, "video_frames", lambda p: [])
    monkeypatch.setattr(vision, "review", lambda imgs, s: {"pass": True})
    shots = [{"id": "a", "kind": "video", "prompt": "good lion", "negative": "", "dur": 4, "species": []},
             {"id": "b", "kind": "video", "prompt": "bad lion", "negative": "", "dur": 4, "species": []}]
    assert zerogpu.generate(shots, tmp_path) == 1
    assert shots[0]["file"].endswith("a.mp4") and "file" not in shots[1]
    assert not list(tmp_path.glob("*_firstframe.jpg"))   # stills never stay as footage


def test_zerogpu_stops_on_quota(tmp_path, monkeypatch):
    import sys
    import types
    from pipeline import qc_cpu
    from pipeline.visuals import zerogpu
    fake = types.ModuleType("gradio_client")
    fake.Client = lambda *a, **k: object()
    monkeypatch.setitem(sys.modules, "gradio_client", fake)
    monkeypatch.setenv("HF_TOKEN", "test")
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise zerogpu.QuotaExhausted("quota")
    monkeypatch.setattr(zerogpu, "still", boom)
    shots = [{"id": str(i), "kind": "video", "prompt": "lion", "negative": "", "dur": 4} for i in range(5)]
    assert zerogpu.generate(shots, tmp_path) == 0 and len(calls) == 1


def test_natural_speed_no_slow_motion():
    # Owner rule (Dec 17 2026): animals move at natural real-time pace.
    src = (ROOT / "pipeline" / "assemble.py").read_text()
    assert "setpts=" not in src and "minterpolate" in src
    cfg = config.channel()["long_form"]
    assert cfg["natural_speed"] and cfg["max_shot_seconds"] <= 5
    from pipeline.visuals import LOOK, NEGATIVE
    assert "natural real-time speed" in LOOK and "slow motion" in NEGATIVE


def test_daily_status_report():
    from pipeline import status
    s = status.summarize("== producing ep1: idea\n  ZeroGPU made 5 clips\n  Kaggle made 20 clips\n"
                         "VISUALS IN PROGRESS: 40/160 clips done", 0)
    assert (s["clips_done"], s["clips_total"], s["zerogpu_today"], s["kaggle_today"]) == (40, 160, 5, 20)
    assert "In progress" in status.render(s)
    assert "failed" in status.render(status.summarize("Traceback\nValueError: x", 1))


def test_owner_production_method():
    from pipeline import quality
    cfg = config.channel()
    assert cfg["quality_bar"] == {"title": 98, "thumbnail": 98, "description": 100, "retention_percent": 60}
    assert cfg["policy"]["image_to_video"] and cfg["providers"]["stock"] == []
    t2v = {"id": "a", "beat": "b1", "file": "a.mp4", "model": "Wan2.1-T2V-1.3B"}
    i2v = {"id": "b", "beat": "b1", "file": "b.mp4", "model": "Wan2.2-I2V-A14B (ZeroGPU) + FLUX.1-schnell frame"}
    assert quality.check_image_to_video([i2v]) == [] and quality.check_image_to_video([t2v])


def test_vision_review_fails_closed(monkeypatch):
    from pipeline import vision
    monkeypatch.setattr(vision.config, "dry_run", lambda: False)

    def down(*a):
        raise RuntimeError("down")
    monkeypatch.setattr(vision, "_gemini", down)
    monkeypatch.setattr(vision, "_cloudflare", down)
    assert vision.review([], {"prompt": "lion", "species": ["lion"]})["pass"] is False
    monkeypatch.setattr(vision, "_gemini", lambda p, i: {"realism": 95, "anatomy_ok": False, "matches_scene": True})
    assert vision.review([], {"prompt": "lion"})["pass"] is False
    monkeypatch.setattr(vision, "_gemini", lambda p, i: {"realism": 95, "anatomy_ok": True, "matches_scene": True})
    assert vision.review([], {"prompt": "lion"})["pass"] is True
