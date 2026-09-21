# CLAUDE.md — loquor

Standing context for this repository. Read at the start of every session.

## What this is

`loquor` (Latin, "I speak") is a **local web app** that records spoken English and
analyses it, built to prepare for the TOEFL iBT Speaking section.

Backend: Python + FastAPI. Frontend: minimal TypeScript. Storage: SQLite. All inference
is local — **recordings never leave the machine**. Ask before adding any hosted API
dependency.

The owner is a Python developer and data scientist. Skip beginner explanation. Prefer
boring, readable, tested code over clever code.

## The one invariant that must never be violated

The app has two modes, and **their metrics are not comparable**:

- **Mode A — read-aloud.** A reference text is displayed; the user reads it. Because the
  target is known, this is *forced alignment against a known transcript*. Output is a
  word-level diff and articulation quality.
- **Mode B — spontaneous.** A prompt (a question, not a script) is displayed; the user
  speaks against a clock after a short prep window. Open ASR. Output is the full
  utterance-fluency metric set.

**Utterance fluency metrics are Mode B only.** They proxy the cognitive cost of
*formulating* language. When the words are supplied, no formulation occurs — a
mid-clause pause while reading means an unfamiliar word or a slipped eye-voice span,
not a formulation breakdown. Computing mean length of run on read-aloud audio produces
a number that looks like progress and tracks nothing.

Enforce structurally, not by convention:
- Every session row carries a mandatory mode discriminator.
- Report views are separate. There is no shared "overall score".
- Acoustic metrics (phonation ratio, pause durations) may be computed for both modes but
  are still reported separately.

If a change would allow a Mode A session and a Mode B session onto one axis, stop and
raise it.

## Domain glossary

From the L2 fluency literature (Segalowitz 2010; Skehan 2003; Tavakoli & Skehan 2005).
Utterance fluency has three components:

- **Speed** — speech rate (syll/total time), articulation rate (syll/phonation time),
  phonation time ratio, mean length of run (syllables between pauses).
- **Breakdown** — pause frequency, duration, and **location**.
- **Repair** — filled pauses (um/uh/er), immediate repetitions, false starts.

**Pause location is the headline metric.** Clause-boundary pauses are normal and
native-like; mid-clause pauses signal formulation breakdown. Never pool the two into a
single "pause rate".

Pause threshold: configurable, default 250 ms, stored per session so the entire history
can be recomputed at a different threshold without re-processing audio.

## Recurring traps

These have bitten before. Check against them on every relevant change.

1. **Never invent a library API.** If unsure a function, parameter, or return shape
   exists as remembered, verify against the installed package (`inspect`, read
   site-packages) or ask. A plausible wrong keyword argument costs more than a question.
2. **Pause boundaries come from the audio, never from ASR timestamp gaps.** The interval
   between two ASR word timestamps is not silence. Acoustic silence detection is the
   source of truth for segmentation; ASR only supplies what was said.
3. **Whisper's native word timestamps are approximate** (cross-attention derived, not
   true forced alignment). At 250 ms thresholds the error is material. Mode A can use a
   stronger alignment path than Mode B because the text is known — use it.
4. **Whisper strips disfluencies.** It is trained toward readable transcripts and drops
   um/uh and silently repairs stutters, which would quietly destroy Mode B repair
   metrics. Any repair metric must carry a confidence flag surfaced in the UI.
5. **Syllable counts from text are estimates.** Record which method produced each count;
   surface the fallback rate rather than hiding it.
6. **Browser audio is not analysis-grade by default.** Echo cancellation, noise
   suppression, and automatic gain control are usually on — AGC pulls room noise up into
   what a VAD reads as speech and corrupts every pause metric. Disable explicitly in
   `getUserMedia` constraints and **verify server-side that they were honoured**;
   browsers do not always comply.
7. **No copyrighted test material.** Do not scrape or embed ETS or other publishers'
   passages and prompts. Self-written and public-domain content only.

## Conventions

- `pyproject.toml`, type hints throughout, `pytest`.
- **Metric functions are pure.** Given intervals and words, return a number. Audio I/O
  and model inference stay at the edges, behind interfaces.
- Raw per-pause and per-word data is persisted so metrics are recomputable without
  re-processing audio. Never store only the aggregate.
- Shared pipeline — capture, normalisation, silence detection, storage — is common to
  both modes. Only alignment and the metric set differ. Do not build two parallel
  pipelines.
- Frontend stays minimal. This is an instrument, not a product.

## Commands

<!-- TODO: fill in after M0 exists. Placeholders — do not trust until verified. -->

```
uv sync && cd frontend && npm install        # install
uv run uvicorn loquor.main:app --reload      # backend dev server (port 8000)
cd frontend && npm run dev                   # frontend dev server (proxies /api)
uv run pytest                                # backend tests
cd frontend && npm test                      # frontend unit tests
cd frontend && npx playwright test           # browser e2e (fake mic, real backend + ASR; slow)
cd frontend && npm run test:ui               # browser ui tests (all /api route-mocked; fast)
uv run ruff check . && uv run mypy           # lint / typecheck
cd frontend && npm run build                 # typecheck + build frontend (serves from dist)
```

## Milestones

Stop at the end of each and wait for review.

- **M0** — Scaffolding: FastAPI skeleton, SQLite schema with mode discriminator, browser
  capture with constraint verification, upload, normalisation to mono.
- **M1** — Shared acoustic layer: silence detection, phonation ratio, pause counts,
  durations, histogram. No ASR. Most trustworthy numbers in the system; feeds both modes.
- **M2** — Mode A complete: text library, reference display, forced alignment, word diff,
  marked-up rendering, per-word audio playback.
- **M3** — Mode B: prompt library, prep/record timers, open ASR, syllable estimation,
  speed metrics, mean length of run, pause timeline.
- **M4** — Repair metrics, with the trap #4 confidence caveat.
- **M5** — Clause-boundary classification, mid/end-clause pause split. Hardest component;
  expect iteration.
- **M6** — Trend reporting: per-metric time series, strictly segregated by mode.

## Maintaining this file

Keep it short. It loads every session. Add a line only when something has been gotten
wrong more than once, or when an invariant would not be obvious from the code. Delete
anything that becomes self-evident from the codebase.

