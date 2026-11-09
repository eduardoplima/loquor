# Rehearsal mode: practising the dissertation defense in loquor

## Context

The owner defends their dissertation on **25/11/2026**. The talk is a 35-slide reveal.js deck
(`/Users/eduardo/Dev/decicontas.br/dissertation/apresentacao/index.html`) and a written script
(`/Users/eduardo/Dev/decicontas.br/docs/apresentacao/roteiro_defesa_30min.md`), one block per
slide (`## S<n> — <title> · ⏱ m:ss`), calibrated at 120 words/min, 33:55 total against a 30-min
target, with cumulative checkpoints at the divider slides.

They want a **training view**: the script block for the current slide on screen, the deck
alongside, **→ advances the slide**, the mic records the whole talk, and at the end they get
feedback on **cadence** (timing per slide vs ⏱, pace, pauses) and on **discourse** (what was said
vs the script). Decisions already taken with the owner:

- Lives in **loquor**, as a new package `src/loquor/rehearsal/` with its own routes, own SQLite
  file and own frontend view. It never writes to the drill/dialogue tables, so the
  "modes are not comparable" invariant is untouched structurally: rehearsal has no mode
  discriminator in `sessions` because it has no row there at all.
- Discourse feedback goes through **`claude -p`** with the game master's recipe (empty cwd, no
  tools, structured output, text on stdin). Script text and transcript go to Anthropic. Audio
  stays local.
- Language is **pt-BR**. ASR: the installed `nyralabs/CrisperWhisper2.0_turbo` carries the
  `<|pt|>` token (code must be exactly `"pt"`, `"pt-BR"` silently disables the language token).
  English-bound pieces (CMUdict syllables, English fillers, clause annotator, MMS alignment on
  `[a-z]` normalised words) are **not** used. Only language-independent metrics are computed.

First usable version this week; refinement after.

## Design

### Session flow

1. **Setup** (`#rehearsal`): page loads the parsed script (`GET /api/rehearsal/script`),
   shows slide 1's text, opens the mic (`openMic()` from `frontend/src/capture.ts`), loads
   the deck in an `<iframe>` with `pointer-events: none` so it can never take keyboard focus.
   Button "Começar" (or Space) starts.
2. **Recording slide n**: the script block for Sn is the main element (large serif text,
   scrollable); the deck iframe shows slide n−1 (reveal `indexh`), driven with
   `iframe.contentWindow.postMessage(JSON.stringify({method: "slide", args: [n-1, 0]}), "*")`.
   One discreet total elapsed clock, like the room clock in a real defense. **No per-slide
   timer, no target shown during the talk** (my call: evaluation is silent during play, as
   everywhere in loquor; the report has all the numbers).
3. **→ pressed**: the recorder **cuts** the current segment (no stop/start, see below), the
   blob is uploaded as the segment for slide n with its client timing, and slide n+1 begins
   immediately. Upload runs in the background with retry; a failed upload is shown in a small
   status line and the talk continues.
4. **→ on S35, or the "Encerrar" button / Esc**: cuts the last segment, uploads it, calls
   `POST /api/rehearsal/sessions/{id}/finish`, closes the mic, navigates to
   `#rehearsal-report=<id>`.
5. **Report**: cadence section renders as soon as all segments are analysed (poll every 2 s
   while `analysis_pending > 0`); the discourse section shows "aguardando parecer" until the
   Claude call returns, then renders.

Going back (←) is not supported during a take; skipping a slide is simply two quick → presses
(the report marks a slide with < 2 s and no speech as "pulado").

**Full runs only** (owner's decision): a take always goes S1 → S35. Partial ranges are a
non-goal; no `first_slide`/`last_slide` fields.

**Pause (owner's decision): Space pauses and resumes.** On pause the recorder cuts the current
segment (uploaded as part k of slide n), the elapsed clock stops, the screen shows "Pausado";
on resume a new part of the same slide begins. Paused time is in no segment, so no metric and
no checkpoint ever sees it. Therefore `rehearsal_segments` carries `part INTEGER NOT NULL`
(unique on `(session_id, slide_n, part)`), and the report concatenates a slide's parts: durations
and words summed, intervals offset by the preceding parts' durations for the timeline, with a
pause count never spanning a part boundary. Space before the take starts it; Space during a take
pauses; Space while paused resumes. The phase machine gains `paused(n)`.

### Segmenting recorder (frontend)

`PcmRecorder` (`frontend/src/recorder.ts`) buffers float32 in memory and only encodes on
`stop()`; 30 min would peak near 1 GB. Add a method `cut(): Blob` to `PcmRecorder` that encodes
the chunks accumulated so far with `encodeWav` and resets `this.chunks`, keeping the
`AudioContext` and worklet running. Zero gap between slides; per-slide memory ≤ ~35 MB (3 min at
48 kHz). `stop()` is unchanged (it is `cut()` + close). Unit-test `cut()` by injecting chunks
(the class needs a small seam: a protected `pushChunk` or a test that drives `onmessage`).

Per-segment WAV at 48 kHz/16-bit mono is ~5.8 MB/min; S14 at 3:00 is ~17 MB. The rehearsal
upload limit is **64 MB** (own constant, not the game's 16 MB).

### Backend package `src/loquor/rehearsal/`

- `script.py` — pure parser. `parse_script(text: str) -> Script` with
  `Script(title, slides: list[ScriptSlide], checkpoints: list[Checkpoint], total_target_s)`,
  `ScriptSlide(n, title, target_s, text, word_count)`, `Checkpoint(slide_n, at_s)`.
  Header regex: `^## S(\d+) — (.+?) · ⏱ (\d+):(\d\d)$`. Body = lines until the next `## ` or `---`.
  Strip the stray unbalanced `"` at block edges and keep paragraphs. Checkpoints parsed from the
  preamble pattern `S(\d+) ≈ (\d+):(\d\d)`. The trailing "Antecipação de perguntas" section is
  ignored. Word count = whitespace tokens. Tested on a small synthetic fixture
  (`tests/fixtures/rehearsal_script.md`, self-written, ~4 slides, with the quirks: unbalanced
  quotes, blank line after header, multi-paragraph, single-newline lines).
- `db.py` — own schema in **`<data_dir>/rehearsal.db`**, opened with `loquor.db.open_connection`
  (reuse the pragmas; do not call `loquor.db.connect`, which applies the drill schema).
  Tables:
  - `rehearsal_sessions(id, started_at, finished_at, status CHECK IN ('recording','finished',
    'abandoned'), language TEXT NOT NULL DEFAULT 'pt', pause_threshold_ms INTEGER NOT NULL,
    script_json TEXT NOT NULL, script_path TEXT, feedback_status CHECK IN ('none','pending',
    'done','failed','unavailable'), feedback_json TEXT, feedback_error TEXT, feedback_model TEXT)`
    — the script is snapshotted per session because the owner edits it until the defense.
  - `rehearsal_segments(id, session_id FK, slide_n, part, client_started_ms, client_ended_ms,
    raw_wav_path, wav_path, sample_rate, duration_ms, capture_meta TEXT, analysis_status
    CHECK IN ('pending','running','done','failed'), analysis_error, asr_words_json, nuclei_json)`
  - `rehearsal_intervals(segment_id FK, kind, start_ms, end_ms)` — raw per-pause data persisted,
    metrics recomputable at another threshold without touching audio.
- `service.py` — `RehearsalService(db_path, recordings_dir, script_path, transcriber getter,
  analysis_queue, feedback: FeedbackProvider)`:
  - `start(pause_threshold_ms)`: reads and parses the script file **fresh**, snapshots it,
    creates the session.
  - `submit_segment(session_id, slide_n, audio: bytes, capture_settings, client timing)`:
    synchronous part = `verify_capture_settings` → write raw wav → `normalize_to_analysis_wav`
    → `detect_intervals` → insert segment + intervals (status `pending`); then
    `analysis_queue.submit(analyze_segment)`. These are the same building blocks
    `ingest.ingest_recording` uses; `ingest_recording` itself is not called because it writes to
    `loquor.db`.
  - `analyze_segment(segment_id)` (worker, own connection, never raises; mirrors
    `game/worker.py:analyze_turn`): `transcribe_words(transcriber, wav, language="pt")` and
    `detect_syllable_nuclei(wav)`; store `asr_words_json` (`words_to_json` from game.worker can
    be imported) and `nuclei_json`; status done/failed with the error text.
  - `finish(session_id)`: marks finished, then submits one queue job `request_feedback` that
    waits for pending segments (the queue is single-worker, so by the time it runs all earlier
    segment jobs are done), builds the feedback request, calls the provider, stores the result.
    Report cadence never waits on feedback.
  - `abandon(session_id)`.
- `metrics.py` — pure, pt-safe. For each slide and pooled over the session:
  - `actual_s` (segment duration), `target_s`, `delta_s`; cumulative actual vs each checkpoint.
  - `words_spoken` (ASR word count), `words_scripted`, `wpm` against **total slide time** (the
    script's 120 wpm calibration is words / total time) and, separately, words per minute of
    speaking window; ratio spoken/scripted.
  - Edge silence of each segment is trimmed with `metrics.acoustic.trim_edge_silence` before
    pause stats, and the transition silence around each → (trailing silence of slide n plus
    leading silence of n+1) is reported as its own per-slide number, never as a pause inside a
    slide.
  - From intervals via `metrics.acoustic`: `phonation_time_ratio`, `pause_stats(intervals,
    threshold, duration)` (count, mean, max, per-minute, histogram), long pauses ≥ 2 s listed with
    timestamps; `acoustic_articulation_rate(len(nuclei), intervals)` (nuclei/s of phonation,
    language-independent).
  - `skipped` flag: duration < 2 s and no speech interval.
  - **Not computed**: pause location (clause annotator is English), syllable-from-text rates,
    repair metrics (English filler list). A small configurable crutch-word counter
    (`muletas`: "né", "tipo", "basicamente", "então", "assim", "ok") is counted from the ASR
    words with a visible caveat that ASR may drop disfluencies (trap 4). Mark it as an estimate
    in the JSON (`crutch_words: {counts, caveat}`).
  - Pooled numbers are **ratios of sums** (total words / total speaking window), never means of
    per-slide values, as in `metrics/dialogue.py`.
- `feedback.py` — `FeedbackProvider` Protocol with `assess(request: FeedbackRequest) ->
  Feedback`, plus `ClaudeFeedback(model, binary, runner)` and `NoFeedback` (when
  `LOQUOR_REHEARSAL_FEEDBACK=""`). The `claude -p` call is shared with the GM: **extract**
  `run_structured(binary, model, system_prompt, stdin, schema, timeout, runner) -> dict` into
  `src/loquor/claude_cli.py` together with the error classification (the `_TRY_LATER_*`
  constants, `unavailable_reason`), raising two generic exceptions `CliUnavailable` /
  `CliFailed`; `game/claude_gm.py` becomes a thin adapter that maps them to
  `GMUnavailable` / `GMFailed`. `tests/test_claude_gm.py` must stay green unchanged.
  - System prompt (Portuguese): coach for a dissertation defense rehearsal; compare, slide by
    slide, the planned text with the verbatim transcript; judge coverage of the points, not
    wording; point out omissions, digressions, hesitation patterns and pacing problems; be
    concrete and brief; never invent content that is not in the transcript. `<`/`>` sanitised as
    in `gm_prompt._data`.
  - stdin: for each slide `S<n> — <title> (planejado m:ss, falado m:ss)`, `ROTEIRO:` text,
    `TRANSCRIÇÃO:` words joined (or `(sem fala)` / `(pulado)` / `(transcrição falhou)`).
  - `--json-schema` (closed, all required): `{overall: {strengths: [str], issues: [str],
    suggestions: [str] (≤3)}, slides: [{n: int, coverage: "completa"|"parcial"|"omitida",
    missed_points: [str], digressions: [str], note: str}]}`; parsed with a pydantic model
    `extra="forbid"`.
  - Default model **`opus`** (my call: latency does not matter here, quality does), overridable
    with `LOQUOR_REHEARSAL_MODEL`. Timeout 300 s. ~15k input tokens per call.
- `report.py` — `build_report(session, segments, intervals, threshold_ms) -> RehearsalReport`
  (dataclass → JSON): session info, per-slide rows (times, words, pauses, timeline intervals
  relative to the segment start, analysis status), totals, checkpoint table, feedback or its
  status. `threshold_ms` is a query parameter defaulting to the session's stored value.
- `routes.py` — `APIRouter(prefix="/api/rehearsal")`:
  - `GET /script` → parsed script (fresh read) or 404 with a clear message when the path is
    not configured or the file is missing.
  - `POST /sessions` `{pause_threshold_ms}` → `{id, script}`.
  - `POST /sessions/{id}/segments` multipart: `audio`, `capture_meta` (JSON), `segment_meta`
    (JSON `{slide_n, client_started_ms, client_ended_ms}`) → `{segment_id, duration_ms,
    capture_verification}`; 409 if the session is not recording; 413 over 64 MB.
  - `POST /sessions/{id}/finish`, `POST /sessions/{id}/abandon`.
  - `GET /sessions` → list (id, started_at, status, total actual, total target).
  - `GET /sessions/{id}/report?threshold_ms=`.
  - `POST /sessions/{id}/feedback/retry` → re-queues the Claude call after a failure.
- Wiring in `app.py:create_app`: new optional params `rehearsal_feedback: FeedbackProvider |
  None`, config from env in `main.py`: `LOQUOR_REHEARSAL_SCRIPT` (path to the .md),
  `LOQUOR_REHEARSAL_DECK` (directory of the deck), `LOQUOR_REHEARSAL_FEEDBACK` (`claude` default
  when `claude` is installed, `""` to disable), `LOQUOR_REHEARSAL_MODEL`. The service reuses the
  app's `loquor-analysis` queue and the lazy transcriber getter. When `LOQUOR_REHEARSAL_DECK` is
  set, mount `StaticFiles(directory=deck_dir, html=True)` at `/rehearsal-deck` **before** the
  frontend mount at `/`. Same origin as the app, so postMessage works and nothing in the deck
  needs changing (it fetches nothing, all vendored). The iframe URL is
  `/rehearsal-deck/index.html?hash=false` (reveal 5.2.1 merges query-string config, so the
  deck stops rewriting its own hash; the parent's `#rehearsal` route is unaffected either way
  since the iframe has its own location). Add `/rehearsal-deck` to the Vite dev proxy next to
  `/api`.
- The shared CrisperWhisper model is loaded under a lock but `transcribe` is not serialised;
  the rehearsal worker and a drill request could call it concurrently. Add a `threading.Lock`
  around `CrisperWhisperTranscriber.transcribe` (one line; existing tests unaffected).

### Frontend

- `frontend/index.html`: nav link `Ensaio` → `#rehearsal`; a `<section id="rehearsal" hidden>`
  with the setup panel, the take layout (script pane + deck iframe + clock + status line) and a
  report container. Portuguese strings hard-coded (the `t()` dictionary leaves unknown strings
  alone, so the view is unaffected by the en/fr switch).
- `frontend/src/main.ts` `handleLocation`: `#rehearsal` and `#rehearsal-report=N` → hide the
  other views, `rehearsal.show(...)`; the language select stays usable.
- `frontend/src/rehearsalPhase.ts` — pure phase machine (`idle → ready → recording(n) ⇄
  paused(n) → finishing → done`, events `start`, `next`, `pause`, `resume`, `finish`, `abort`,
  `segmentUploaded`, `uploadFailed`), unit-tested like `gamePhase.test.ts`.
- `frontend/src/rehearsal.ts` — `initRehearsal(): RehearsalViewHandle {show, hide, isBusy}`:
  key handling on `window` (→ = next, Space = start / pause / resume, Esc = finish with a
  two-press guard), the iframe driver, the recorder, the upload queue (sequential, retries ×3,
  failed blobs kept in memory until finish for a last retry, never blocks the next slide), the
  clock (excludes paused time).
- `frontend/src/rehearsalApi.ts` — typed fetch wrappers for the routes above.
- `frontend/src/rehearsalReport.ts` — `renderRehearsalReport(container, report)`: header with
  totals (actual vs target, overall wpm vs 120, phonation ratio); checkpoint table (slide,
  planned, actual, delta, coloured); per-slide table with a per-row timeline reusing
  `timelineHtml` from `speaking.ts` with `pause_locations: []`; long-pause list; crutch words
  with caveat; discourse section (overall strengths/issues/suggestions, then per-slide coverage
  badges with missed points) or its pending/failed state with a retry button.
- Styles appended to `styles.css` under a `.rehearsal` namespace; the take layout is a two-column
  grid (script 55% / deck 45%) that stacks under 1020 px.
- Vitest: `rehearsalPhase.test.ts`, `recorder.cut` test. Playwright UI test
  `frontend/e2e/rehearsal.spec.ts` with all `/api/rehearsal/**` mocked (pattern of
  `game.spec.ts`): start, press → three times, Space pause/resume once (two parts uploaded for
  that slide), finish, see the report; also assert the fake track label guard. Add it to `playwright.ui.config.ts` `testMatch`.

### Docs

- Save this design as `docs/superpowers/specs/2026-11-09-rehearsal-design.md` (first task).
- CLAUDE.md: one line under "What this is" (rehearsal is a fourth view with its own DB and no
  shared axis; pt-BR; feedback via `claude -p`), the env vars in Commands, and a milestone line
  **R1**. Keep it short.

## Acceptance

- `uv run pytest`, `uv run ruff check .`, `uv run mypy`; `cd frontend && npm test && npm run
  build && npm run test:ui`.
- Manual end-to-end on the real material:
  ```
  LOQUOR_REHEARSAL_SCRIPT=/Users/eduardo/Dev/decicontas.br/docs/apresentacao/roteiro_defesa_30min.md \
  LOQUOR_REHEARSAL_DECK=/Users/eduardo/Dev/decicontas.br/dissertation/apresentacao \
  uv run uvicorn loquor.main:app --reload
  ```
  Open `#rehearsal`, check 35 blocks parsed with ⏱ summing to 33:55 and 7 checkpoints; start;
  → through at least five slides speaking Portuguese; finish; the report shows per-slide times,
  wpm, pauses, and the Claude discourse section arrives within a few minutes. Confirm
  `data/loquor.db` gained no rows (sqlite `SELECT count(*) FROM sessions` before/after) and
  `data/rehearsal.db` exists.
- Confirm the deck iframe follows → (slide number in the deck footer) and that arrow keys never
  reach the iframe (click on it, press →, parent still advances).
