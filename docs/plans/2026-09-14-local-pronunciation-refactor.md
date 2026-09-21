# Local pronunciation reliability refactor Implementation Plan

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task.

**Goal:** Improve reliability and testability of existing local English/French pronunciation inference without unsupported model-quality claims.

**Architecture:** Retain the verified WavLM + XLSR feature contract and CNAM phoneme recognizer. Extract pure scoring calculations and shared normalized-audio input validation; enforce consistent segment result contracts. Preserve mode segregation and historical JSON. No cloud calls or automatic model downloads.

**Tech Stack:** Python, PyTorch, torchaudio, pytest, existing local model artifacts.

## Evidence and scope

User chose local inference and authorized documentation downloads plus local tests/inference. Pinned English upstream pipeline verified: phone inventory, 1058-dimensional features, raw CTC frame duration, and GOP formula match existing implementation. No superior replacement is established. French model is a recognizer, not a scoring head. No accuracy improvement should be claimed from this refactor.

Working tree contains extensive pre-existing uncommitted work, including all pronunciation files. Preserve it; do not commit, reset, delete recordings, or alter unrelated features.

## Task 1: Shared input validation and pure English features

Files: create src/loquor/pronunciation/audio.py and features.py; modify engine.py and french.py; create tests/test_pronunciation_audio.py and tests/test_pronunciation_features.py.

1. Write failing tests first: PCM16/mono/16kHz constraints, duration boundaries, empty/silent input behavior; deterministic synthetic tensors proving expected-minus-best-competitor GOP (excluding blank), raw frame durations, hidden-state pooling, invalid spans/nonfinite inputs.
2. Run `uv run pytest tests/test_pronunciation_audio.py tests/test_pronunciation_features.py -q` and verify actual expected failures.
3. Extract existing calculations preserving scorer numerics and documented feature order. Share normalized WAV reading/limits between English and French; preserve API behavior, not-assessed silence and no inference downloads. Correct inaccurate weights_only=True module documentation; do not casually alter checkpoint loader or training contract.
4. Add English integration regression tests with controlled model doubles to show the production engine calls the pure calculations, rejects invalid outputs and excludes fillers; no new thresholds without calibration.
5. Run targeted tests and existing pronunciation tests. Any algorithm change must version results; pure parity refactors should retain existing versions.

## Task 2: Result validation and immutable segmented merge

Files: modify src/loquor/pronunciation/segmented.py; expand tests/test_segmented_pronunciation.py.

1. Read actual current interfaces. Write failing tests for incorrect returned words even on short recordings; mixed model_version/score_kind/target_accent/calibration across chunks; merging must not mutate assessor-owned results.
2. Verify failures, implement shared validation and copy-on-merge with specific errors, preserve atomic saving and cleanup.
3. No pooling Mode A/Mode B or languages. Preserve exact original recording timeline and existing playback behavior.
4. Run targeted tests and whole backend suite.

## Verification

- `uv run pytest`
- `uv run ruff check src/loquor/pronunciation tests/test_pronunciation_audio.py tests/test_pronunciation_features.py tests/test_segmented_pronunciation.py`
- `uv run mypy` (report baseline/unrelated failures accurately)
- frontend `npm test` and `npm run build` to verify unchanged JSON compatibility.
- Exercise real English model with generated tests/fixtures/speech_gaps.wav and exact spoken transcript; real French with newly generated eSpeak synthetic speech normalized to PCM16 mono 16kHz. Save result JSON in a dedicated temporary artifact directory. No user recordings, no upload, no DB writes. Synthetic audio proves execution, not learner-scoring accuracy.
- Independent spec review followed by quality review, fix material findings, rerun verification.
- Report retained models, exact changed behavior, observed test counts, inference execution results and limitations. Do not claim upgraded model weights or measured accuracy gains.
