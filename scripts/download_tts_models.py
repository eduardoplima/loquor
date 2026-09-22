"""Explicitly download the pinned Kokoro weights and voices; nothing of yours is sent."""

from huggingface_hub import hf_hub_download

from loquor.game.tts_assets import ASSETS, REPO, REVISION, model_dir

if __name__ == "__main__":
    root = model_dir()
    for name in ASSETS:
        print(f"Downloading {name}", flush=True)
        hf_hub_download(REPO, name, revision=REVISION, local_dir=root)
    print(f"Voice models ready in {root}")
