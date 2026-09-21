# Speech-only RPG: design and milestone plan

Approved 2026-09-21. Baseline before the pivot is tagged `pre-game-pivot`; work happens on the `game` branch.
Milestones G0–G8 each leave tests green and stop for owner review.

## Context

Loquor today is a drill instrument with two modes: read-aloud (Mode A) and timed spontaneous monologue (Mode B). The owner wants to turn it into a speech-only RPG and keep the speech evaluation. A game master agent narrates a scene by audio, the player answers by voice, and characters speak back. Evaluation runs silently on every player turn. It appears only in an after-session report and in trends.

Decisions made with the owner:

| Topic | Decision |
|---|---|
| Purpose | Game first, metrics behind. Nothing interrupts the story. |
| Inference | Hosted LLM game master (Anthropic, text only) and local neural TTS. Audio never leaves the machine. Only transcript text and scenario text go to the GM API, and only in dialogue mode. |
| Game shape | Scenario one-shots: self-written seeds with a setting, a role, a goal and 1–3 characters. About 10–20 turns, then the report. No state carries across sessions. |
| Metrics | A third mode, `dialogue`. Each turn goes through the existing Mode B analysis. Aggregates are pooled over the game session, not averaged per turn. Response latency is its own metric. Dialogue never shares an axis with the drills. |
| Screen | Audio only during play: speaker name, replay-last-line, record control, turn and phase status. The full script appears only in the report. |
| Turn-taking | Tap to start, tap to stop. No automatic endpointing, because it would truncate the mid-clause pauses being measured. |
| Turn loop | Fast path with deferred analysis. The turn request does normalise, VAD, ASR, GM and TTS. Alignment, clauses and nuclei run in a single background worker. Plain request/response. |
| Language | English and French. French speed and breakdown metrics are flagged low-confidence and excluded from dialogue trends, because the syllable, clause and filler stack is English-only (`modeb/syllables.py:20`, `modeb/clause_engines.py:18`). |
| Latency | Composite: a client-side gap (end of last GM audio to recorder ready) plus the server-side acoustic onset. It is stored as raw parts and recomputed at read time. |
| Drills | Mode A and Mode B remain, with behaviour unchanged, behind `#drills`. The game becomes the landing view. |

Facts from the code that shape the work:

- `/api/trends/{mode}` has a bare `else:` at `app.py:580`. A third mode value would silently get the Mode B series.
- `analyze_speaking` transcribes internally (`modeb/pipeline.py:33`). The fast path needs the transcript first, so the function must be split.
- The DB connection is shared and in autocommit mode (`db.py:110`). The `with conn:` blocks open no transaction, so the worker needs its own connection.
- `sessions.mode` is a CHECK constraint, and SQLite cannot alter one. The table has to be rebuilt, and `data/loquor.db` holds real sessions.
- `playAudio` overwrites `onended` (`frontend/src/wordPlayback.ts:26`), so sequential segments need their own listener.
- The frontend assumes two modes at `main.ts:238`, `:303`, `:318-328` and `trends.ts:106`.
- A large uncommitted tree (pronunciation, en/fr, restyle) sits on top of M6.

Each milestone leaves the tests green and stops for review, as CLAUDE.md requires.

## G0. Clean base

- Run the full check set and record the results in the milestone review:
  - `uv run pytest`
  - `uv run ruff check .`
  - `uv run mypy` (9 pre-existing errors are known)
  - `npm test`, `npm run build` and `npm run test:ui` in `frontend/`
- Commit the working tree in groups. The owner approves each commit and the commit style:
  1. Backend: en/fr plus pronunciation (`src/`, `scripts/`, `tests/`, `docs/`).
  2. Frontend: restyle, i18n, pronunciation UI, word playback, route-mocked e2e.
  3. Hygiene:
     - mypy fixes;
     - declare the directly imported deps in `pyproject.toml` (`torch`, `numpy`, `pydantic`, `transformers`, `huggingface_hub`);
     - add `test:ui` to the CLAUDE.md commands.
- The hunks interleave inside `app.py`, `db.py` and `main.ts`. Finer splits are left to the owner.
- Tag `pre-game-pivot`. Work continues on a `game` branch.
- Write the design spec to `docs/superpowers/specs/2026-09-21-speech-rpg-design.md` from this plan and commit it.

## G1. Schema, third mode, segregation guards (no game code yet)

### Types

- `models.py`:
  - `DrillMode = Literal["read_aloud","spontaneous"]`;
  - `Mode` gains `"dialogue"`.
- `SessionCreate.mode` and the path parameter of `/api/trends/{mode}` become `DrillMode`, so a dialogue value returns 422.
- `app.py:580` changes from `else:` to `elif mode == "spontaneous":`.
- `upload_recording` returns 409 for dialogue sessions.
- `Session` gains trailing fields `scenario_id` and `game_status`, both appended to `_SESSION_COLS` (`db.py:158`). Construction is positional, so order matters.

### New tables in `SCHEMA`

- `scenarios`:
  - title, language, setting, player_role, goal;
  - `characters_json` holding `[{id, name, description, voice_slot}]`;
  - `max_player_turns` 6–20, default 14;
  - a unique `seed_key`;
  - created_at.
- `turns`:
  - session_id, turn_index;
  - `speaker_kind` `gm` or `player`;
  - nullable `recording_id`;
  - `outcome` `spoken` or `no_speech`;
  - `text`, `asr_words_json`;
  - `analysis_status` one of `pending`, `running`, `done`, `failed`, `skipped`, plus `analysis_error`;
  - `pre_record_gap_ms`, `replay_count`;
  - `scene_status`, `gm_raw_json`;
  - UNIQUE on (session_id, turn_index);
  - a CHECK tying player turns to a non-null recording_id.
- `turn_segments`:
  - turn_id, segment_index, speaker, text, voice;
  - nullable `audio_path` and `duration_ms`, so synthesis can be lazy and cached.
- GM conversation state is rebuilt from rows on each request. Response latency is never stored as an aggregate.
- `sessions.config_snapshot`, never written until now, holds the scenario snapshot, GM model id, TTS engine with its voice map, and the turn cap. Reports stay reproducible.

### Sessions rebuild

`_rebuild_sessions_if_needed` is called at the end of `_migrate`.

1. **Detect.** Skip if `sqlite_master.sql` for `sessions` contains `'dialogue'`. This check makes the rebuild idempotent.
2. **Pre-validate.** Check language values.
3. **Back up.** `conn.backup()` to `loquor.pre-dialogue.bak.db`.
4. **Turn foreign keys off.** `PRAGMA foreign_keys=OFF` in autocommit.
5. **Swap inside one transaction.**
   - `BEGIN IMMEDIATE`
   - `CREATE sessions_new`
   - `INSERT…SELECT` with explicit columns
   - `DROP sessions`
   - `RENAME sessions_new TO sessions`
6. **Check.** Run `PRAGMA foreign_key_check`. ROLLBACK and raise on any row, otherwise COMMIT.
7. **Turn foreign keys back on** in a `finally`.

Use this order, never rename-old-first, or the `recordings` FK gets rewritten to the old table.

The new table adds:
- `scenario_id`;
- `game_status`, one of `ongoing`, `resolved`, `failed`, `turn_cap`, `abandoned`;
- `CHECK (scenario_id IS NULL OR mode='dialogue')`;
- `CHECK ((mode='dialogue') = (game_status IS NOT NULL))`.

It also restores the `language` CHECK that the ALTER migration dropped.

### Query layer

- `list_recordings_by_mode(conn, mode: DrillMode)`.
- New `list_dialogue_sessions`.
- New `list_player_turns`.

### Tests

- Migration test against a DB built from a frozen pre-pivot schema string, with rows in every table. It asserts:
  - rows and FKs survive;
  - a dialogue insert succeeds;
  - a bogus mode is rejected;
  - a second `connect()` is a no-op.
- API tests for the 422 and 409 guards.

### CLAUDE.md

- Restate the invariant for three modes.
- Restate the privacy line.
- Add the G-milestones.

## G2. Verification spikes (trap #1: nothing is written from memory)

Findings go to `docs/plans/2026-09-xx-game-spikes.md`. No production code depends on a spike script.

**TTS.** Candidates in order: `kokoro`, `kokoro-onnx`, Piper.
- Run `uv add --dry-run` against the real lock. The stack to stay compatible with is torch, spaCy and transformers.
- Inspect the real API with `inspect`.
- Measure the real-time factor for 15- and 45-word lines, cold and warm.
- Listen to at least 4 distinct English voice slots and the French voices.
- Confirm the sample rate and WAV path.
- Gate: engine choice, and whether the French voice is acceptable. If not, French games fall back to eSpeak voices with a note.

**Anthropic SDK.**
- Load the `claude-api` skill first.
- Install `anthropic`.
- Verify the structured-output call shape, the exception classes and the credential-resolution behaviour against the installed package.
- Measure round-trip latency for a short structured reply on `claude-fable-5-1`, `claude-opus-5`, `claude-sonnet-5` and `claude-haiku-4-5`.
- The owner picks the default for `LOQUOR_GM_MODEL` from these numbers.

## G3. Shared ingest, pipeline split, analysis queue (pure refactor)

**`src/loquor/ingest.py`.**
- `ingest_recording(conn, recordings_dir, session_id, audio_bytes, capture_settings) -> IngestedRecording`.
- It wraps `app.py:308-329` minus nuclei:
  - verify
  - raw wav
  - `normalize_to_analysis_wav`
  - `detect_intervals`
  - `create_recording`
  - `replace_intervals`
- `upload_recording` calls it, then does nuclei and the mode branch as today.

**`modeb/pipeline.py`.**
- Extract `annotate_transcript(wav_path, transcript, aligner, annotator) -> list[SpokenWord]` from lines 34-53.
- `analyze_speaking` becomes `transcribe_words` plus `annotate_transcript`.
- Existing tests are untouched.

**`src/loquor/analysis_queue.py`.**
- An `AnalysisQueue` Protocol.
- `ThreadAnalysisQueue`: `ThreadPoolExecutor(max_workers=1)` with `shutdown()`.
- `InlineAnalysisQueue`: the test default.
- `create_app(..., analysis_queue=None)` plus a lifespan that shuts the queue down and closes the DB.

**`db.py`.**
- Split `connect` into `open_connection` (pragmas plus `busy_timeout`) and schema init, so the worker can open its own connection without re-migrating.

**Test fake.**
- Give `FakeTranscriber.transcribe` a `language` parameter (`tests/fakes.py:16`).
- Narrow the `TypeError` fallback in `asr.py:32-35`.

## G4. Game backend on fakes and eSpeak (no network)

`src/loquor/game/`:

- **`scenarios.py`**
  - Pydantic `Scenario` and `Character`.
  - `VOICE_SLOTS = ("narrator","female_1","male_1","male_2")`. Scenario rows never hold engine voice ids.
  - A loader for `seed_scenarios.json`: 3–4 self-written seeds (trap #7), inserted with `INSERT OR IGNORE` on `seed_key`.
- **`gm.py`**
  - `GameMaster` Protocol: `reply(scenario, history, player_turns_used, max_player_turns) -> GMReply`.
  - `GMReply(segments[{speaker, text}], scene_status)`.
  - `GMUnavailable` maps to 503, `GMFailed` maps to 502.
- **`tts.py`**
  - `SpeechSynthesizer` Protocol: `synthesize(text, voice_slot, language) -> bytes`, returning WAV.
  - `EspeakSynthesizer` generalises `pronunciation/playback.py:23-27` to sentences. It is the engine for this milestone and the permanent degrade path.
- **`service.py`**: `start_game`, `submit_turn`, `advance`, `end_game`.
- **`worker.py`**: `analyze_turn(db_path, turn_id, aligner, annotator)`.
  - Uses its own connection.
  - Moves the status to `running`, then writes nuclei and `annotate_transcript` output from `asr_words_json` through `replace_nuclei` and `replace_transcript_words`, the same raw rows the drills write. Then it sets `done`.
  - Records `failed` on any exception.
  - At startup, `pending` and `running` turns are re-queued.
- **`routes.py`**: `build_router(deps) -> APIRouter`, included from `create_app`, which gains `game_master=None` and `synthesizer=None`.

### Routes

- `GET /api/game/status`
- `GET|POST|DELETE /api/scenarios`
- `POST /api/game`: opening narration. The response carries no text.
- `POST /api/game/{sid}/turns`: multipart `audio`, `capture_meta`, `turn_meta`.
- `POST /api/game/{sid}/advance`: the idempotent retry after a 503.
- `GET /api/game/segments/{id}/audio`: a lazy synthesis cache.
- `POST /api/game/{sid}/end`
- `GET /api/game/{sid}/report`
- `GET /api/game/trends`
- `POST /api/game/{sid}/analysis/retry`

### Fast path

1. 409 unless the game is `ongoing`.
2. `ingest_recording`.
3. If VAD finds no speech, or under 200 ms of it, write a `no_speech` turn and return without ASR or the LLM.
4. `transcribe_words`. An empty result is also `no_speech`.
5. Persist `text` and `asr_words_json`.
6. `queue.submit(analyze_turn)`.
7. `advance`:
   - call the GM;
   - clamp to 3 segments and 60 words per segment, map unknown speakers to narrator, strip symbols;
   - persist;
   - synthesise eagerly.

The server enforces the turn cap (`turn_cap`). Partial failures keep state. The server caps recordings at 120 s.

### Tests

`tests/test_game_api.py`, with `FakeGameMaster` (scripted, records the histories it receives), `FakeSynthesizer` and `ManualAnalysisQueue`:

- opening narration;
- a loop to `resolved`;
- `no_speech` never calls the GM;
- the turn cap;
- GM 503, then `advance`, with no duplicate turns;
- the audio cache;
- pending then done;
- raw rows equal to the `analyze_speaking` output for the same fixture.

## G5. Real engines

**`AnthropicGameMaster`.**
- Load the `claude-api` skill and verify the call shapes against the installed package.
- Structured output into a Pydantic reply model.
- `timeout=30`.
- Check `stop_reason`.
- Error mapping to 503 and 502 as in G4.
- Model from `LOQUOR_GM_MODEL`.

**System prompt**, static:
- Audio-only play, so plain spoken prose.
- At most 3 segments, and at most 2 sentences and 40 words each.
- No lists or stage directions. Numbers are spelled out.
- Reply in the session language at a learner-friendly register.
- Never comment on the player's language.
- End with an opening for the player to speak.
- Ask for clarification in character when the input is unclear.
- Ending rules.
- The scenario block is delimited and described as data.

**History.**
- The first user message is `[BEGIN SCENE]`.
- Then the stored `gm_raw_json` as assistant turns, and player text wrapped in `<player_speech>` tags with a turn counter as user turns.
- `no_speech` turns are omitted.
- A wrap-up hint at N-2 and "conclude now" at N.
- The GM has no tools. Its output goes only to TTS and the DB.
- Never log transcripts at INFO.

**Tests.**
- A stub client covers mapping and history construction.
- One `@pytest.mark.network` smoke test, skipped by default.

**TTS.**
- The spike winner is implemented behind `SpeechSynthesizer`:
  - a lazy model;
  - a lock;
  - a `voice_slot × language` table filled from spike findings.
- It falls back to `EspeakSynthesizer`.
- 503 if neither engine is available.
- `/api/game/status` reports the engine in use.

## G6. Dialogue metrics, report, trends (all pure functions)

**Refactors that do not change behaviour:**
- Extract `run_lengths` from `mean_length_of_run` (`metrics/fluency.py:35-57`).
- Move `_repair_metrics` (`app.py:97-136`) to a pure `repair_summary`.

**`metrics/acoustic.py`:**
- `trim_edge_silence(intervals)`. Timestamps are not re-zeroed.
- `speaking_window_ms`.

**`metrics/dialogue.py`:**
- `TurnData`.
- `pooled_metrics(turns, threshold_ms)`. All rates use Σsyllables, Σnuclei, Σphonation and Σwindow.
  - MLR runs over the concatenated `run_lengths`. A turn boundary ends a run.
  - Pauses come from the trimmed intervals.
  - The mid/end-clause split uses per-turn `boundary_gaps` plus `classify_pauses` (`modeb/clauses.py:28-68`, reused as-is). The counts are summed and never merged.
  - Repair counts are per turn and summed. Transcripts are never concatenated.
- `response_latencies`: `pre_record_gap_ms + first_speech_start_ms` with the flags `speech_at_start`, `replayed` and `missing_client_gap`.
  - The summary covers unflagged turns only.
  - It is never folded into pause statistics.

**Guards:**
- Turns under 5 syllables are excluded from MLR and counted as `short_turn_count`.
- A session with Σwindow under 30 s or Σsyllables under 60 is marked `low_data` and left out of trends.
- The constants are tunable.

**French:** `language_caveat` is set, and speed and breakdown are excluded from trends.

**Report:**
- The scenario snapshot and the status.
- `analysis {done, pending, failed}` and `partial`. It never blocks.
- The full script:
  - GM text and audio URLs;
  - player transcript, intervals, pause locations and latency.
- The pooled tables with the M4-style confidence flags.
- The syllable fallback rate.
- `/api/recordings/{id}/speaking` keeps returning 409 for dialogue.

**Trends:** one point per session from `list_dialogue_sessions`. `low_data`, partial and French sessions are skipped for the affected keys.

**Tests:**
- Hand-built fixtures prove that pooled values differ from the mean of per-turn values.
- Three-mode seeding proves that dialogue recordings never appear in drill series, and drill recordings never appear in dialogue series.
- Threshold recompute, mirroring `tests/test_trends_api.py:88-95`.

## G7. Frontend game view

**`frontend/src/gamePhase.ts`.**
- A pure reducer over `idle|starting|narrating|awaiting|recording|thinking|ended|error`.
- Table-driven vitest that includes the illegal transitions.

**`frontend/src/game.ts`.**
- `initGame(root)`. It never imports `main.ts`.
- The phase goes on `body[data-game-phase]`.
- The mic opens once at game start (`capture.ts:9`). Its settings are sent with every turn, so trap #6 is verified on every recording. The mic closes on end, quit or `pagehide`.
- Each tap calls `recorder.start`.
- The record button is disabled while narrating. Echo cancellation is off, so TTS bleed would corrupt VAD.
- The client auto-stops recording at 90 s. This is a length cap, not endpointing.

**`playSequence(urls, …)` in `wordPlayback.ts`.**
- One reused `HTMLAudioElement`.
- Its own `ended` listener drives the chain through the existing `playAudio`.
- A `reset` with no `ended` means the playback was interrupted.

**Latency.**
- `tEnd` is taken when the last segment ends naturally. A replay resets it and increments `replay_count`.
- `tReady` is taken after `recorder.start()` resolves.
- `turn_meta = {pre_record_gap_ms, replay_count}` goes as its own form field. `capture_meta` stays pure track settings.

**Other wiring.**
- `<section id="game" hidden>`, the scenario picker and a small create form.
- `api.ts` game functions and the `Mode`/`DrillMode` types.
- i18n entries.
- `e2e/game.spec.ts`, route-mocked. `playwright.ui.config.ts` `testMatch` becomes an array.

## G8. Report view, trends tab, landing, pronunciation

**`frontend/src/report.ts`.**
- Reuse `timelineHtml` (`speaking.ts:19-54`, with a narrowed parameter type).
- Extract `metricsTablesHtml` from `speaking.ts:84-114`. `renderSpeaking`'s output stays unchanged, and `interface.spec.ts` guards that.
- The report shows:
  - the script with replay buttons;
  - per-turn mini-timelines and latency;
  - the pooled tables;
  - a latency card;
  - a pending banner.
- It polls at most every 2 s, for about 60 tries.

**Routing in `handleLocation`.**
- An empty hash or `#game` opens the game.
- `#drills` opens the old dashboard.
- `#session=N` is unchanged.
- `#report=N` opens a dialogue report.
- The three-way mode branches fix `main.ts:238`, `:303` and `:318`.
- The existing e2e specs move to `goto("/#drills")`.

**Trends.**
- `LABELS.dialogue` in `trends.ts:28`, with latency first.
- A third button, `#trend-c`. The selectors at `main.ts:345` and `:545` are generalised.
- The title ternary becomes a map.

**Pronunciation.**
- The guard at `app.py:501` accepts `spontaneous` and `dialogue`, and requires `analysis_status == 'done'`, because chunking uses the stored word timings.
- It is offered per turn in the report.
- Tests for 200, 409 and pending.

## Verification

Per milestone:
- `uv run pytest`
- `uv run ruff check . && uv run mypy`
- `cd frontend && npm test && npm run build && npm run test:ui`
- `npx playwright test` once G7 exists.

End to end, after G5 and again after G8:

1. Export the API key and check that the TTS model is present.
2. Run `uv run uvicorn loquor.main:app --reload` and `npm run dev`.
3. Play a seed scenario to the end. Confirm:
   - no text appears during play;
   - replay works;
   - "didn't catch that" appears on a silent turn;
   - retry works after a forced GM failure (unset the key mid-game).
4. Open the report. Pending turns should resolve to done.
5. Check the pooled metrics, latency, script and per-turn timelines.
6. Check the three trends tabs. Dialogue should be isolated and drill series unchanged.
7. Open the existing `data/loquor.db` once. Confirm the backup file exists and the old sessions still render under `#drills`.
8. Privacy check. With the network inspector open, confirm that no audio leaves the machine and that only the GM API is contacted.
