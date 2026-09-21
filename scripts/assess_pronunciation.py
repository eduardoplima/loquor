"""Assess a local WAV against reviewed text; outputs experimental word/phone evidence."""

import argparse
from pathlib import Path

from loquor.pronunciation.engine import LocalPronunciationAssessor
from loquor.pronunciation.french import FrenchPronunciationAssessor

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("--transcript-file", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--language", choices=["en", "fr"], default="en")
    args = parser.parse_args()
    assessor = (FrenchPronunciationAssessor() if args.language == "fr"
                else LocalPronunciationAssessor())
    result = assessor.assess(args.audio, args.transcript_file.read_text())
    args.output.write_text(result.model_dump_json(indent=2) + "\n")
    print(f"Saved experimental assessment to {args.output}")
