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
import json
import os
import subprocess
import sys
import time

T0 = time.time()
BUDGET_S = float(os.environ.get("NF_GPU_BUDGET_S", 8 * 3600))
MAX_VIDEO = int(os.environ.get("NF_MAX_VIDEO_SHOTS", 24))
OUT = "/kaggle/working"
IN = os.path.dirname(glob.glob("/kaggle/input/**/job.json", recursive=True)[0])
job = json.load(open(f"{IN}/job.json"))
if job["kind"] in ("voice", "vc"):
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
    os.system("pip install -q -U diffusers transformers accelerate sentencepiece imageio imageio-ffmpeg ftfy")
    videos = [s for s in items if s["kind"] == "video"][:MAX_VIDEO]
    if videos:
        from diffusers import AutoencoderKLWan, WanPipeline
        from diffusers.utils import export_to_video

        mid = "Wan-AI/Wan2.1-T2V-1.3B-Diffusers"
        vae = AutoencoderKLWan.from_pretrained(mid, subfolder="vae", torch_dtype=torch.float32)
        pipe = WanPipeline.from_pretrained(mid, vae=vae, torch_dtype=torch.float16)
        pipe.enable_model_cpu_offload()
        per_clip = None
        for s in videos:
            if per_clip and left() < per_clip * 1.5 + 3600:   # keep an hour for stills
                break
            t = time.time()
            frames = pipe(prompt=s["prompt"][:800], negative_prompt=s["negative"], height=480, width=832,
                          num_frames=81, guidance_scale=5.0, num_inference_steps=30).frames[0]
            export_to_video(frames, f"{OUT}/{s['id']}.mp4", fps=16)
            manifest[s["id"]] = {"model": "Wan2.1-T2V-1.3B"}
            per_clip = time.time() - t
        del pipe
        torch.cuda.empty_cache()

    from diffusers import FluxPipeline

    pipe = FluxPipeline.from_pretrained("black-forest-labs/FLUX.1-schnell", torch_dtype=torch.float16)
    pipe.enable_model_cpu_offload()
    for s in items:
        if s["id"] in manifest or left() < 600:
            continue
        img = pipe(s["prompt"][:700], height=768, width=1344, guidance_scale=0.0, num_inference_steps=4,
                   max_sequence_length=256,
                   generator=torch.Generator("cpu").manual_seed(hash(s["id"]) & 0xFFFF)).images[0]
        img.save(f"{OUT}/{s['id']}.png")
        manifest[s["id"]] = {"model": "FLUX.1-schnell"}


EXAGGERATION = {"hushed": 0.35, "matter-of-fact": 0.45, "warm": 0.5, "awe": 0.6, "tense": 0.65, "urgent": 0.8}


def voice():
    import torchaudio as ta
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS

    ref = f"{IN}/voice_reference.wav"
    model = ChatterboxMultilingualTTS.from_pretrained(device="cuda")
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
    model = ChatterboxVC.from_pretrained("cuda")
    for it in items:   # {id, src}
        wav = model.generate(f"{IN}/{it['src']}", target_voice_path=ref)
        ta.save(f"{OUT}/{it['id']}.wav", wav, model.sr)
        manifest[it["id"]] = {"model": "chatterbox-vc"}


{"visuals": visuals, "voice": voice, "vc": vc}[job["kind"]]()
json.dump(manifest, open(f"{OUT}/manifest.json", "w"))
print(f"done: {len(manifest)}/{len(items)} items in {(time.time() - T0) / 60:.0f} min")
