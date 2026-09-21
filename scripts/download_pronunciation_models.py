"""Explicitly download pinned weights; no user audio is read or transmitted."""

import argparse

from huggingface_hub import hf_hub_download

from loquor.pronunciation.assets import ASSETS, FRENCH_ASSETS, model_dir

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=["en", "fr", "all"], default="en")
    args = parser.parse_args()
    assets = (ASSETS if args.language != "fr" else ()) + (
        FRENCH_ASSETS if args.language != "en" else ()
    )
    root = model_dir()
    for folder, repo, revision, names in assets:
        for name in names:
            print(f"Downloading {folder}/{name}", flush=True)
            hf_hub_download(repo, name, revision=revision, local_dir=root / folder)
    print(f"Pronunciation models ready in {root}")
