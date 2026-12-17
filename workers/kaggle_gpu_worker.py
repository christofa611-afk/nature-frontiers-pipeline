"""Kaggle GPU worker. Reads job.json from the attached private dataset and runs one of:

  kind = "visuals"  FLUX.1-schnell stills + Wan 2.1 T2V-1.3B clips (both Apache-2.0)
  kind = "vc"       Chatterbox voice conversion: neutral-accent read -> owner's voice tone
  kind = "voice"    Chatterbox (MIT) narration cloned from the owner's reference recording
                    (voice_reference.wav in the dataset), English + dub languages,
                    expressiveness driven by each beat's delivery cue

Pushed and polled by pipeline/visuals/kaggle.py.
NOT TESTED ON A REAL GPU from the build environment. Expect to tune batch sizes / offloading
on the first run (see docs/SETUP.md, "First GPU run").
"""
import glob
import hashlib
import json
import os
import subprocess
import sys
import time

T0 = time.time()
MAX_VIDEO = int(os.environ.get("NF_MAX_VIDEO_SHOTS", 6))
OUT = os.environ.get("NF_WORKER_OUT", "/kaggle/working")
IN = os.environ.get("NF_WORKER_IN") or os.path.dirname(glob.glob("/kaggle/input/**/job.json", recursive=True)[0])
DEV = os.environ.get("NF_DEVICE", "cuda")   # "cpu" when run as a local fallback on the GitHub runner
job = json.load(open(f"{IN}/job.json"))
BUDGET_S = float(job.get("budget_s") or os.environ.get("NF_GPU_BUDGET_S", 8 * 3600))
if job["kind"] in ("voice", "vc") and DEV == "cuda":
    # Install BEFORE torch is imported: chatterbox pins its own torch/numpy versions.
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "chatterbox-tts"], capture_output=True, text=True)
    print("pip chatterbox-tts:", r.returncode, r.stderr[-1500:], flush=True)
    # chatterbox pins torch 2.6; Kaggle's torchvision is built for a newer torch and breaks transformers imports.
    # Chatterbox doesn't use torchvision, so remove it (transformers then skips its vision helpers).
    r = subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchvision"], capture_output=True, text=True)
    print("pip uninstall torchvision:", r.returncode, flush=True)
import torch  # noqa: E402
items = job["items"]
manifest = {}


def left():
    return BUDGET_S - (time.time() - T0)


def visuals():
    """Stills for EVERY shot first (fast), then hero video clips in the time left (mp4 wins over png)."""
    if DEV == "cuda":
        os.system("pip install -q -U diffusers transformers accelerate sentencepiece imageio imageio-ffmpeg ftfy")
    from diffusers import EulerDiscreteScheduler, StableDiffusionXLPipeline, UNet2DConditionModel
    from huggingface_hub import hf_hub_download
    from safetensors.torch import load_file

    # SDXL base 1.0 (CreativeML Open RAIL++-M) + SDXL-Lightning 4-step UNet (OpenRAIL++): ungated, commercial use OK
    base = "stabilityai/stable-diffusion-xl-base-1.0"
    dt = torch.float16 if DEV == "cuda" else torch.bfloat16
    w, h = (1344, 768) if DEV == "cuda" else (1024, 576)
    todo = [s for s in items if not os.path.exists(f"{OUT}/{s['id']}.png")]
    ffdir = None
    if job.get("video_only"):
        todo = []   # owner rule: no still images as footage
    if job.get("i2v"):
        # Owner rule: every scene = clean AI still -> image-to-video. Stills are FIRST FRAMES only (kept apart,
        # never returned as footage).
        ffdir = f"{OUT}/firstframes"
        os.makedirs(ffdir, exist_ok=True)
        todo = [s for s in items if s["kind"] == "video" and not os.path.exists(f"{ffdir}/{s['id']}.png")][
            : int(job.get("max_video") or len(items))]
    # Low-memory order (the CPU runner has 8 GB): encode every prompt first, free the text encoders, then load the UNet.
    if not todo:
        return _videos_i2v(ffdir) if ffdir else _videos()
    pipe = StableDiffusionXLPipeline.from_pretrained(base, unet=None, torch_dtype=dt, variant="fp16").to(DEV)
    embeds = {}
    with torch.no_grad():
        for s in todo:
            pe, _, ppe, _ = pipe.encode_prompt(s["prompt"][:600], device=DEV, num_images_per_prompt=1,
                                               do_classifier_free_guidance=False)
            embeds[s["id"]] = (pe, ppe)
    pipe.text_encoder = pipe.text_encoder_2 = None
    import gc
    gc.collect()
    with torch.device("meta"):
        unet = UNet2DConditionModel.from_config(UNet2DConditionModel.load_config(base, subfolder="unet"))
    unet.load_state_dict(load_file(hf_hub_download("ByteDance/SDXL-Lightning", "sdxl_lightning_4step_unet.safetensors"),
                                   device="cpu"), assign=True)
    unet = unet.to(DEV, dt)
    gc.collect()
    pipe.unet = unet
    pipe.scheduler = EulerDiscreteScheduler.from_config(pipe.scheduler.config, timestep_spacing="trailing")
    print(f"stills model ready at {(time.time() - T0) / 60:.1f} min; {len(todo)} shots", flush=True)
    for n, s in enumerate(todo):
        if left() < 600:
            break
        pe, ppe = embeds[s["id"]]
        img = pipe(prompt_embeds=pe.to(DEV), pooled_prompt_embeds=ppe.to(DEV), num_inference_steps=4,
                   guidance_scale=0.0, width=w, height=h,
                   generator=torch.Generator(DEV).manual_seed(int(hashlib.md5(s["id"].encode()).hexdigest()[:6], 16))
                   ).images[0]
        if ffdir:
            img.save(f"{ffdir}/{s['id']}.png")
        else:
            img.save(f"{OUT}/{s['id']}.png")
            manifest[s["id"]] = {"model": "SDXL-Lightning"}
        if n % 5 == 0:
            print(f"  still {n}/{len(todo)} at {(time.time() - T0) / 60:.1f} min", flush=True)
    del pipe, unet
    torch.cuda.empty_cache() if DEV == "cuda" else None
    return _videos_i2v(ffdir) if ffdir else _videos()


def _videos():
    max_video = len(items) if job.get("video_only") else int(job.get("max_video", MAX_VIDEO))
    if DEV != "cuda":
        print("no GPU: video generation skipped", flush=True)
        return
    videos = [s for s in items if s["kind"] == "video"][:max_video]
    if not videos:
        return
    from diffusers import AutoencoderKLWan, WanPipeline
    from diffusers.utils import export_to_video

    mid = "Wan-AI/Wan2.1-T2V-1.3B-Diffusers"   # Apache-2.0
    vae = AutoencoderKLWan.from_pretrained(mid, subfolder="vae", torch_dtype=torch.float32)
    vpipe = WanPipeline.from_pretrained(mid, vae=vae, torch_dtype=torch.float16)
    vpipe.enable_model_cpu_offload()
    qc = _ClipQC()
    per_clip = None
    for s in videos:
        if per_clip and left() < per_clip * 1.3 + 300:
            break
        t = time.time()
        best = None
        for attempt in range(1 + QC_RETRIES):
            g = torch.Generator("cpu").manual_seed(int(hashlib.md5(s["id"].encode()).hexdigest()[:6], 16) + attempt)
            frames = vpipe(prompt=s["prompt"][:800], negative_prompt=s["negative"], height=480, width=832,
                           num_frames=_frames(s), guidance_scale=5.0, num_inference_steps=20, generator=g).frames[0]
            score = qc.score(frames, s)
            if best is None or score["total"] > best[1]["total"]:
                best = (frames, score)
            print(f"  {s['id']} try {attempt + 1}: photoreal {score['photoreal']:.2f} "
                  f"subject {score['subject']:.2f}", flush=True)
            if score["pass"] or left() < 900:
                break
        frames, score = best
        export_to_video(frames, f"{OUT}/{s['id']}.mp4", fps=16)
        manifest[s["id"]] = {"model": "Wan2.1-T2V-1.3B", "qc": score}
        per_clip = (time.time() - t) / (attempt + 1)
        print(f"  clip {s['id']} in {(time.time() - t) / 60:.1f} min, qc pass={score['pass']}", flush=True)


def _videos_i2v(ffdir):
    """LTX-Video (2B, open weights) image-to-video from each scene's first frame, at real-time length (24 fps).
    Every clip passes the photoreal + subject check, else it is retried with a new seed or left out."""
    if DEV != "cuda":
        print("no GPU: video generation skipped", flush=True)
        return
    from diffusers import LTXImageToVideoPipeline
    from diffusers.utils import export_to_video
    from PIL import Image

    vids = [s for s in items if s["kind"] == "video" and os.path.exists(f"{ffdir}/{s['id']}.png")]
    if not vids:
        return
    pipe = LTXImageToVideoPipeline.from_pretrained(LTX_MODEL, torch_dtype=torch.float16)
    pipe.vae.to(torch.float32)
    pipe.enable_model_cpu_offload()
    pipe.vae.enable_tiling()
    qc = _ClipQC()
    first_qc = {}
    per_clip = None
    print(f"I2V model ready at {(time.time() - T0) / 60:.1f} min; {len(vids)} scenes", flush=True)
    for s in vids:
        if per_clip and left() < per_clip * 1.3 + 300:
            break
        img = Image.open(f"{ffdir}/{s['id']}.png").convert("RGB").resize((832, 480), Image.LANCZOS)
        fq = qc.score([img], s)
        first_qc[s["id"]] = fq
        if not fq["pass"]:
            print(f"  {s['id']}: first frame failed check {fq}; skipped", flush=True)
            continue
        t = time.time()
        best = None
        for attempt in range(1 + QC_RETRIES):
            g = torch.Generator("cpu").manual_seed(int(hashlib.md5(s["id"].encode()).hexdigest()[:6], 16) + attempt)
            frames = pipe(image=img, prompt=s["prompt"][:800], negative_prompt=s["negative"], width=832, height=480,
                          num_frames=_frames24(s), num_inference_steps=40, guidance_scale=3.0,
                          decode_timestep=0.03, decode_noise_scale=0.025, generator=g).frames[0]
            score = qc.score(frames, s)
            if best is None or score["total"] > best[1]["total"]:
                best = (frames, score)
            if score["pass"] or left() < 900:
                break
        frames, score = best
        if score["pass"]:
            export_to_video(frames, f"{OUT}/{s['id']}.mp4", fps=24)
            manifest[s["id"]] = {"model": "LTX-Video-2B I2V + SDXL-Lightning first frame", "qc": score}
        per_clip = (time.time() - t) / (attempt + 1)
        print(f"  {s['id']} I2V in {(time.time() - t) / 60:.1f} min, qc {score}", flush=True)


LTX_MODEL = os.environ.get("NF_LTX_MODEL", "Lightricks/LTX-Video")


def _frames24(s):
    """Real-time length at 24 fps (+0.3 s spare), as 8k+1 frames for LTX, max 161 (6.7 s)."""
    n = int(24 * (float(s.get("dur", 3)) + 0.3))
    return min(161, (n // 8) * 8 + 1 + (8 if n % 8 else 0))


def _frames(s):
    """Real-time length: 16 fps x shot seconds (+0.3 s spare), as 4k+1 frames for Wan, max 81 (5 s).
    Owner rule: natural pace, so clips are never stretched into slow motion afterwards."""
    n = int(16 * (float(s.get("dur", 3)) + 0.3))
    return min(81, (n // 4) * 4 + 1 + (4 if n % 4 else 0))


QC_RETRIES = int(os.environ.get("NF_QC_RETRIES", "2"))
PHOTOREAL_MIN = float(os.environ.get("NF_PHOTOREAL_MIN", "0.85"))
SUBJECT_MIN = float(os.environ.get("NF_SUBJECT_MIN", "0.50"))


class _ClipQC:
    """Zero-shot CLIP check on 3 frames: is it a real photograph (not cartoon/CGI/painting), and does the
    animal the narration names actually appear? Owner rule: photoreal only, visuals match narration."""

    STYLES = ["a real wildlife documentary photograph", "a cartoon", "an anime drawing", "an illustration",
              "a 3D render, CGI", "a painting", "a video game screenshot",
              "an AI image of an animal with deformed anatomy or extra legs", "a blurry smeared distorted image"]

    def __init__(self):
        from transformers import CLIPModel, CLIPProcessor
        mid = "openai/clip-vit-large-patch14"
        self.model = CLIPModel.from_pretrained(mid, torch_dtype=torch.float16).to(DEV).eval()
        self.proc = CLIPProcessor.from_pretrained(mid)

    @torch.no_grad()
    def _probs(self, images, texts):
        x = self.proc(text=texts, images=images, return_tensors="pt", padding=True).to(DEV)
        x["pixel_values"] = x["pixel_values"].half()
        return self.model(**x).logits_per_image.float().softmax(-1).mean(0).cpu()

    def score(self, frames, shot):
        import numpy as np
        from PIL import Image
        picks = [frames[i] for i in (len(frames) // 6, len(frames) // 2, len(frames) * 5 // 6)]
        imgs = [Image.fromarray((np.asarray(f) * 255).astype("uint8")) if np.asarray(f).dtype != np.uint8
                else Image.fromarray(np.asarray(f)) for f in picks]
        photoreal = float(self._probs(imgs, self.STYLES)[0])
        named = [sp for sp in shot.get("species", []) if sp.lower() in shot["prompt"].lower()]
        subject = 1.0
        if named:
            labels = [f"a photo of a {sp}" for sp in named] + [
                "a photo of an empty landscape", "a photo of a river with no animals", "a photo of a person"]
            subject = float(self._probs(imgs, labels)[: len(named)].sum())
        ok = photoreal >= PHOTOREAL_MIN and subject >= SUBJECT_MIN
        return {"photoreal": round(photoreal, 3), "subject": round(subject, 3), "pass": ok,
                "total": round(photoreal + subject, 3)}


EXAGGERATION = {"hushed": 0.35, "matter-of-fact": 0.45, "warm": 0.5, "awe": 0.6, "tense": 0.65, "urgent": 0.8}


def voice():
    import torchaudio as ta
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS

    ref = f"{IN}/voice_reference.wav"
    model = ChatterboxMultilingualTTS.from_pretrained(device=DEV)
    print(f"voice model loaded in {(time.time() - T0) / 60:.1f} min; {len(items)} lines", flush=True)
    for n, it in enumerate(items):   # {id, text, lang, delivery}
        if n % 20 == 0:
            print(f"  line {n}/{len(items)} at {(time.time() - T0) / 60:.1f} min", flush=True)
        ex = EXAGGERATION.get(it.get("delivery", ""), 0.5)
        wav = model.generate(it["text"], language_id=it.get("lang", "en"), audio_prompt_path=ref,
                             exaggeration=ex, cfg_weight=0.4 if ex > 0.6 else 0.5)
        ta.save(f"{OUT}/{it['id']}.wav", wav, model.sr)
        manifest[it["id"]] = {"model": "chatterbox-multilingual-v3", "exaggeration": ex}


def vc():
    """Voice conversion: keeps the neutral read's accent and timing, swaps in the owner's voice tone."""
    import torchaudio as ta
    from chatterbox.vc import ChatterboxVC

    ref = f"{IN}/voice_reference.wav"
    model = ChatterboxVC.from_pretrained(DEV)
    for it in items:   # {id, src}
        wav = model.generate(f"{IN}/{it['src']}", target_voice_path=ref)
        ta.save(f"{OUT}/{it['id']}.wav", wav, model.sr)
        manifest[it["id"]] = {"model": "chatterbox-vc"}


{"visuals": visuals, "voice": voice, "vc": vc}[job["kind"]]()
json.dump(manifest, open(f"{OUT}/manifest.json", "w"))
print(f"done: {len(manifest)}/{len(items)} items in {(time.time() - T0) / 60:.0f} min")
