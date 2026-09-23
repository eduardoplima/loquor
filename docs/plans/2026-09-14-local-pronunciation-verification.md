# Local pronunciation refactor verification

## Delivered

Retained existing English WavLM scorer/XLSR alignment and French CNAM phoneme recognition; no replacement model established as better. Extracted shared WAV validation and pure English feature calculations, rejecting malformed and nonfinite inputs. English model outputs now checked for nonfinite values before clamping/sigmoid. Segment results validate word coverage and metadata consistently and copy before timestamp mutation. Updated the test assessor to return every transcript word.

Model feature contract checked against pinned upstream pipeline; no new calibrated scoring or accuracy claims. French remains heuristic phoneme similarity. No cloud integrations, user recordings uploaded, model downloads, or commits. Existing worktree retained.

## Final observed checks

- `uv run pytest -q`: 270 passed in 45.31 s.
- Targeted ruff across pronunciation module, new tests, segment tests, and test fakes: all checks passed.
- `npm test` from frontend: 8 tests passed in 4 files.
- `npm run build` from frontend: TypeScript and Vite build passed.
- `git diff --check`: passed for tracked changes (untracked files are not included by git).
- Independent spec review: PASS. Independent quality review: APPROVED.
- `uv run mypy`: failed, 9 errors in 7 files. Remaining errors concern existing WavLM `.to` typing, French helper re-export, and FakeTranscriber protocol signatures. New test files have no remaining typing errors. A clean pre-refactor mypy baseline was not recorded.

## Blocked verification

Real-weight English/French synthetic-audio smoke tests did NOT run: the environment prerequisite command was denied after earlier permission was granted. The denied path was not retried or bypassed. No smoke output artifacts exist. Unit tests use synthetic tensors and controlled inference doubles; they do not demonstrate actual model loading or pronunciation accuracy. Do not label this refactor fully inference-verified.

## Real-weight smoke run (2026-09-22)

Both assessors were run on real weights through `scripts/assess_pronunciation.py`:

- English, `speech_gaps.wav` ("Testing one two three four five six seven"): all eight words
  scored `experimental`, 84.8–95.4, `score_kind: model_prediction`, 9.4 s including load.
- French, a Kokoro-synthesised line ("Bonjour, je voudrais acheter des légumes pour ce
  soir."): all nine words scored, `score_kind: phoneme_similarity`, 66.7–100. The nasal in
  "Bonjour" was heard as `ɔ̃`, which also confirms Kokoro's French voice carries nasal vowels.

The refactor is now inference-verified for both languages on this machine. Accuracy against
human ratings remains unmeasured, as the doc above states.
