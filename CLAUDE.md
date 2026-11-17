# CLAUDE.md — loquor

Standing context for this repository. Read at the start of every session.

## What this is

`loquor` (Latin, "I speak") is a **local web app**: a speech-only RPG (a game master
narrates scenes by audio, the user answers by voice, characters speak back) over a speech
evaluation stack. Evaluation runs silently on every spoken turn and is shown only in the
after-session report and in trends. The original drills (Mode A, Mode B) remain as a
secondary view. Design: `docs/superpowers/specs/2026-09-21-speech-rpg-design.md`.

Backend: Python + FastAPI. Frontend: minimal TypeScript. Storage: SQLite. **Audio never
leaves the machine**: ASR, alignment, scoring and TTS are local. The one hosted
dependency is the game master, which receives transcript text and scenario text, in
dialogue mode only. It runs through a CLI on one of the owner's subscription logins, never
an API key: Claude Code print mode (`LOQUOR_GM=claude`, the default choice, text goes to
Anthropic) or the Codex CLI (`LOQUOR_GM=codex`, text goes to OpenAI). Both are agent
harnesses: they must only ever run in an empty directory, Claude with `--tools ""` and Codex
with the read-only sandbox, never in this repo. Ask before adding any other hosted dependency.

The rehearsal view (`#rehearsal`) has its own `rehearsal.db` and routes, shares no axis with the
three modes, and sends script and transcript text for feedback via the shared `claude_cli`.
The script is seeded once from `LOQUOR_REHEARSAL_SCRIPT` into `rehearsal.db` and edited there
during pauses or in the review view (`#rehearsal-script`); the file is never re-read (to reseed, delete the `rehearsal_scripts` row with `PRAGMA foreign_keys=ON`).
Design: `docs/superpowers/specs/2026-11-09-rehearsal-design.md`.

The JURIX tab (`#jurix`) drills English content read from `LOQUOR_JURIX_DIR` (scripts, terms,
numbers, `say.tsv` spoken forms, `lexicon.tsv` for words outside CMUdict): attempts are scored
per phoneme and stored in `jurix.db`, and each script has a timed English rehearsal with its own
`jurix-rehearsal-<slug>.db`. Neither shares an axis with the three modes or with the pt
rehearsal. The supplementary lexicon applies only to JURIX attempts (`assess_with_lexicon`).
Design: `docs/superpowers/specs/2026-11-16-jurix-drills-design.md`.

The owner is a Python developer and data scientist. Skip beginner explanation. Prefer
boring, readable, tested code over clever code.

## The one invariant that must never be violated

The app has three modes, and **their metrics are not comparable**:

- **Mode A — read-aloud.** A reference text is displayed; the user reads it. Because the
  target is known, this is *forced alignment against a known transcript*. Output is a
  word-level diff and articulation quality.
- **Mode B — spontaneous.** A prompt (a question, not a script) is displayed; the user
  speaks against a clock after a short prep window. Open ASR. Output is the full
  utterance-fluency metric set.
- **Dialogue — the game.** Short reactive turns to an interlocutor, no prep window. Each
  turn runs through the Mode B analysis, but aggregates are **pooled over the whole game
  session** (sums of syllables, phonation, runs, pauses across turns), never averaged
  per turn: mean length of run on one 5 s turn is noise. The silence before a turn is
  **response latency**, its own metric, never a formulation pause. Different planning
  condition from Mode B, so never the same axis.

**Utterance fluency metrics are Mode B and dialogue only.** They proxy the cognitive cost of
*formulating* language. When the words are supplied, no formulation occurs — a
mid-clause pause while reading means an unfamiliar word or a slipped eye-voice span,
not a formulation breakdown. Computing mean length of run on read-aloud audio produces
a number that looks like progress and tracks nothing.

Enforce structurally, not by convention:
- Every session row carries a mandatory mode discriminator.
- Report views are separate. There is no shared "overall score".
- Acoustic metrics (phonation ratio, pause durations) may be computed for every mode but
  are still reported separately.
- The drill endpoints take `DrillMode` and cannot see dialogue; dialogue sessions are
  created and read only through the game routes.

If a change would allow sessions of two different modes onto one axis, stop and raise it.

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
8. **CrisperWhisper on Portuguese** inserts spurious short words ('ou', 'e', 'o') after nasal
   endings and tags a spoken 'um' as `[UM]`; never count those as fillers.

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

```
uv sync && cd frontend && npm install        # install
uv run python scripts/download_tts_models.py # game voices (Kokoro, ~315 MB, pinned); eSpeak until then
uv run uvicorn loquor.main:app --reload      # backend dev server (port 8000)
LOQUOR_GM=scripted uv run uvicorn loquor.main:app --reload   # same, with the canned game master
LOQUOR_GM=claude uv run uvicorn loquor.main:app --reload     # same, narrated by Claude sonnet via `claude -p` (~4 s/reply)
LOQUOR_GM=codex uv run uvicorn loquor.main:app --reload      # same, narrated via the Codex CLI (~7 s/reply)
LOQUOR_REHEARSAL_SCRIPT=path/to/roteiro.md LOQUOR_REHEARSAL_DECK=path/to/deck uv run uvicorn loquor.main:app --reload   # same, with the rehearsal view (pt-BR; LOQUOR_REHEARSAL_FEEDBACK='' to keep text local)
LOQUOR_JURIX_DIR=path/to/jurix/talk uv run uvicorn loquor.main:app --reload   # same, with the JURIX tab (en drills + timed rehearsals)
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

M0–M8 (drills, trends, pronunciation, en/fr, restyle) are done; see `git log`. The game
milestones, detailed in the design doc:

- **G0** — Clean base: pre-pivot work committed, tagged `pre-game-pivot`. *Done.*
- **G1** — Schema: `dialogue` mode, sessions rebuild with backup, scenarios/turns tables, *Done.*
  drill endpoints walled off from dialogue.
- **G2** — Spikes: local TTS engine and Anthropic SDK verified against installed packages, *Done.*
  latency measured. No production code depends on a spike.
- **G3** — Pure refactor: shared ingest, `analyze_speaking` split, single-worker analysis *Done.*
  queue.
- **G4** — Game backend on fakes + eSpeak: scenarios, turn loop, deferred analysis, routes. *Done.*
- **G5** — Real game master (Claude Code or Codex CLI) and Kokoro voices behind their Protocols. *Done.*
- **G6** — Pooled dialogue metrics, response latency, report, dialogue trends. *Done.*
- **G7** — Frontend game view and phase machine. Audio only during play. *Done.*
- **G8** — Report view, third trends tab, game as landing view, per-turn pronunciation. *Done.*
- **R1** — Rehearsal view: per-slide capture, pt cadence metrics, claude -p discourse feedback. *Done.*
- **R2** — Living script: edit while paused, persisted across takes, `.md` download, before/final/spoken report. *Done.*
- **R3** — Script review view: every slide with the deck beside an editable text, saved on blur, no session, take playback. *Done.*
- **J1** — JURIX backend: content loader and lint, per-call lexicon, `jurix.db`, drill routes. *Done.*
- **J2** — JURIX tab: term, number and sentence drills with phoneme scores, weak words. *Done.*
- **J3** — Timed English rehearsal per JURIX script: rehearsal profiles, instantiable view. *Done.*

## Maintaining this file

Keep it short. It loads every session. Add a line only when something has been gotten
wrong more than once, or when an invariant would not be obvious from the code. Delete
anything that becomes self-evident from the codebase.

