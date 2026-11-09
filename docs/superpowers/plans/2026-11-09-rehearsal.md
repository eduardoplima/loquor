# Rehearsal Mode Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A fourth loquor view where the owner rehearses a 35-slide dissertation defense in Portuguese: the script block on screen, the deck in an iframe, → to advance, Space to pause, and a report on cadence (local metrics) and discourse (`claude -p`).

**Architecture:** New package `src/loquor/rehearsal/` with its own SQLite file (`rehearsal.db`), its own router under `/api/rehearsal`, and its own frontend view at `#rehearsal`. Audio is cut per slide in the browser and analysed on the existing single-worker queue (VAD at upload, ASR + syllable nuclei deferred). The `claude -p` recipe is lifted out of the game master into `loquor/claude_cli.py` and shared.

**Tech Stack:** Python 3.12, FastAPI, SQLite, CrisperWhisper (language `"pt"`), Silero VAD, parselmouth; TypeScript + Vite, Vitest, Playwright; reveal.js 5.2.1 deck driven by postMessage.

**Spec:** `docs/superpowers/specs/2026-11-09-rehearsal-design.md`

## Global Constraints

- Nothing in `rehearsal/` writes to `loquor.db` or imports `loquor.ingest.ingest_recording`; the drill/dialogue `sessions` table never gets a rehearsal row.
- ASR language code is exactly `"pt"`; never `"pt-BR"`.
- Only language-independent metrics: no CMUdict syllables, no English filler list, no clause annotator, no MMS alignment.
- Script text and transcript may go to Anthropic through `claude -p` only, with `--tools ""`, `--setting-sources ""`, `--strict-mcp-config`, `--no-session-persistence`, an empty temporary cwd, the transcript on stdin never in argv. stdout/stderr of the CLI are classified, never forwarded.
- Per-segment upload limit 64 MB. Default pause threshold 250 ms, stored per session.
- Raw intervals, ASR words and nuclei are persisted per segment; every metric is recomputable from the DB without audio.
- Pooled numbers are ratios of sums, never means of per-slide values.
- UI copy for the rehearsal view is Portuguese and hard-coded; nothing is added to `frontend/src/i18n.ts`.
- Commit style: lowercase imperative subject, no attribution trailers. Every task ends with `uv run pytest && uv run ruff check . && uv run mypy` green (backend) or `cd frontend && npm test && npm run build` green (frontend).

## Review Focus

1. A segment of pure silence or under 2 s (two quick → presses): must be stored, analysed without error (`detect_intervals` yields one silence; ASR is skipped when speech < 100 ms), and reported as `skipped`. Test in Task 4 (`test_silent_segment_is_analysed_as_no_words`) and Task 5 (`test_slide_under_two_seconds_without_speech_is_skipped`).
2. The script file changed between sessions: an old session's report must still use its own snapshot. Test in Task 4 (`test_session_keeps_its_own_script_snapshot`).
3. An upload that fails mid-take must not stop the next slide; the blob is retried and a final retry runs at finish. Test in Task 9 (`uploadQueue` unit test `retries a failed upload and keeps order`).
4. `claude` not installed or not logged in: the report must show the cadence section and a clear "parecer indisponível" state with retry, never a 500. Test in Task 6 (`test_unavailable_cli_marks_feedback_unavailable`) and Task 7 (`test_report_is_served_while_feedback_is_pending_or_unavailable`).
5. Arrow keys after the user clicks the deck: the iframe has `pointer-events: none`, so focus stays on the parent. Test in Task 11 (Playwright: click the iframe area, press →, slide advances).

---

### Task 0: Spike — Portuguese through CrisperWhisper (opus; throwaway, scratchpad only)

**Files:** none in the repo. Script and audio live in the session scratchpad directory.

**Interfaces:**
- Consumes: `loquor.asr.CrisperWhisperTranscriber().transcribe(wav_path, language="pt")`, `loquor.audio.normalize.normalize_to_analysis_wav`.
- Produces: a go/no-go for Task 4's ASR path.

- [ ] **Step 1: Synthesise ~60 s of pt-BR speech** with `say -v Luciana -o spike.aiff -f text.txt` (text: the first three paragraphs of S4 in the owner's script, read from `/Users/eduardo/Dev/decicontas.br/docs/apresentacao/roteiro_defesa_30min.md`; do not copy the text into the repo), then `normalize_to_analysis_wav` to 16 kHz mono.
- [ ] **Step 2: Transcribe** with `language="pt"` and `word_timestamps=True` through the installed class; print the words joined and the first/last five `(text, start_ms, end_ms)`.
- [ ] **Step 3: Judge**: word error rate by eye under ~15 %, accents preserved (`não`, `decisões`), timestamps strictly non-decreasing. Time the call. Repeat with a 3-minute file (S14's text) and record seconds on MPS.
- [ ] **Step 4: Report** the transcript sample, timings and verdict in the task result. **Gate:** if unusable, stop; the fallback (not in this plan) is `faster-whisper large-v3-turbo` behind the `Transcriber` Protocol.

---

### Task 1: Script parser

**Files:**
- Create: `src/loquor/rehearsal/__init__.py` (empty), `src/loquor/rehearsal/script.py`
- Create: `tests/fixtures/rehearsal_script.md`, `tests/test_rehearsal_script.py`

**Interfaces:**
- Produces:
  ```python
  class ScriptError(ValueError): ...
  @dataclass(frozen=True)
  class ScriptSlide: n: int; title: str; target_s: int; text: str; word_count: int
  @dataclass(frozen=True)
  class Checkpoint: slide_n: int; at_s: int
  @dataclass(frozen=True)
  class Script: title: str; slides: list[ScriptSlide]; checkpoints: list[Checkpoint]; total_target_s: int
  def parse_script(text: str) -> Script
  def script_to_json(script: Script) -> str
  def script_from_json(text: str) -> Script
  ```

- [ ] **Step 1: Write the fixture** `tests/fixtures/rehearsal_script.md` (self-written, 4 slides): a `# Título` line, a `> ` preamble containing `Checkpoints: S2 ≈ 0:40 · S4 ≈ 2:10`, `---`, then blocks `## S1 — Capa · ⏱ 0:30` (text wrapped in `"…"`), `## S2 — Divisor · ⏱ 0:05` (blank line after header, text `"Começo."`), `## S3 — Corpo · ⏱ 1:25` (three paragraphs, unbalanced closing `"` only, one paragraph of lines separated by single newlines), `## S4 — Fim · ⏱ 0:30`, then `---` and `# Antecipação de perguntas` with one `**1. …?**` question.
- [ ] **Step 2: Write the failing tests** in `tests/test_rehearsal_script.py`:
  ```python
  def test_parses_every_block_with_target_seconds():  # 4 slides; targets [30, 5, 85, 30]; total_target_s == 150
  def test_titles_and_numbers():                       # slides[2].n == 3, slides[2].title == "Corpo"
  def test_text_keeps_paragraphs_and_drops_edge_quotes():  # slides[0].text has no '"'; slides[2].text.count("\n\n") == 2
  def test_word_count_is_whitespace_tokens():
  def test_checkpoints_from_preamble():                # [Checkpoint(2, 40), Checkpoint(4, 130)]
  def test_trailing_question_section_is_ignored():     # no slide titled with "Antecipação"
  def test_no_blocks_raises_script_error():            # parse_script("# x\n") -> ScriptError
  def test_json_round_trip():                          # script_from_json(script_to_json(s)) == s
  def test_owner_script_shape_if_present():            # skip unless the real file exists; then 35 slides, total 2035 s, 7 checkpoints
  ```
- [ ] **Step 3: Run** `uv run pytest tests/test_rehearsal_script.py -v` → FAIL (import error).
- [ ] **Step 4: Implement `script.py`.** Header regex `^## S(\d+) — (.+?) · ⏱ (\d+):(\d\d)\s*$`; a block's body runs to the next `## ` line or a `---` line; strip leading/trailing whitespace and one stray `"` at each edge of the whole body; collapse 3+ newlines to 2; checkpoint regex `S(\d+) ≈ (\d+):(\d\d)` over the text before the first block; title = first line starting with `# ` (empty string when absent). JSON via `dataclasses.asdict` / explicit reconstruction.
- [ ] **Step 5: Run** the tests → PASS; `uv run ruff check . && uv run mypy` clean.
- [ ] **Step 6: Commit** `git add src/loquor/rehearsal tests/fixtures/rehearsal_script.md tests/test_rehearsal_script.py && git commit -m "rehearsal: script parser with per-slide targets and checkpoints"`.

---

### Task 2: Shared `claude -p` client (opus)

**Files:**
- Create: `src/loquor/claude_cli.py`, `tests/test_claude_cli.py`
- Modify: `src/loquor/game/claude_gm.py` (becomes an adapter; keep its docstring's verification notes)
- Unchanged and must stay green: `tests/test_claude_gm.py`

**Interfaces:**
- Produces:
  ```python
  class CliUnavailable(Exception): ...   # retry later may work
  class CliFailed(Exception): ...        # answered but not usefully
  Runner = Callable[..., "subprocess.CompletedProcess[str]"]
  DEFAULT_BINARY = "claude"
  def unavailable_reason(binary: str = DEFAULT_BINARY, runner: Runner = subprocess.run) -> str | None
  def run_structured(*, system_prompt: str, request: str, schema: dict[str, Any], model: str,
                     binary: str = DEFAULT_BINARY, runner: Runner = subprocess.run,
                     timeout: float = 90, tmp_prefix: str = "loquor-claude-") -> dict[str, Any]
  ```
  `run_structured` builds exactly the argv `claude_gm.reply` builds today, runs in a `TemporaryDirectory(prefix=tmp_prefix)`, and applies today's classification table (FileNotFoundError/TimeoutExpired → `CliUnavailable`; non-zero exit with `_TRY_LATER_TEXT` → `CliUnavailable` else `CliFailed`; non-JSON / non-dict → `CliFailed`; `is_error` with status in `{401,403,408,429}` or ≥ 500 → `CliUnavailable` else `CliFailed`; missing/non-dict `structured_output` → `CliFailed`). Returns the `structured_output` dict.

- [ ] **Step 1: Write failing tests** `tests/test_claude_cli.py` reusing a copy of `FakeClaude` from `tests/test_claude_gm.py` (move it to `tests/fakes.py` as `FakeClaude` and import it from both test files):
  ```python
  def test_argv_has_no_tools_no_settings_no_session_and_request_only_on_stdin()
  def test_runs_in_an_empty_temporary_directory()      # cwd_listing == []
  @pytest.mark.parametrize(...)  # the same (fake, exception) table as test_claude_gm, with CliUnavailable/CliFailed
  def test_error_messages_never_echo_the_request()     # "stamp" not in str(error)
  def test_unavailable_reason_requires_logged_in_true()
  ```
- [ ] **Step 2: Run** → FAIL (module missing).
- [ ] **Step 3: Implement `claude_cli.py`** by moving the code out of `claude_gm.py`.
- [ ] **Step 4: Rewrite `ClaudeGameMaster`** to call `claude_cli.unavailable_reason` and `claude_cli.run_structured(system_prompt=system_rules(scenario), request=scene_request(...), schema=REPLY_SCHEMA, model=self.model, binary=self.binary, runner=self.runner, timeout=TIMEOUT_SECONDS, tmp_prefix="loquor-gm-")`, mapping `CliUnavailable → GMUnavailable` and `CliFailed → GMFailed` with the same message text.
- [ ] **Step 5: Run** `uv run pytest tests/test_claude_cli.py tests/test_claude_gm.py -v` → all PASS; full suite, ruff, mypy clean.
- [ ] **Step 6: Commit** `git commit -am "claude cli: shared structured-output runner extracted from the game master"` (add the new files first).

---

### Task 3: Rehearsal database

**Files:**
- Create: `src/loquor/rehearsal/db.py`, `tests/test_rehearsal_db.py`

**Interfaces:**
- Consumes: `loquor.db.open_connection(path)`, `loquor.db.transaction(conn)`, `loquor.models.Interval`.
- Produces:
  ```python
  SessionStatus = Literal["recording", "finished", "abandoned"]
  FeedbackStatus = Literal["none", "pending", "done", "failed", "unavailable"]
  AnalysisStatus = Literal["pending", "running", "done", "failed"]
  @dataclass(frozen=True)
  class RehearsalSession: id: int; started_at: str; finished_at: str | None; status: SessionStatus;
      language: str; pause_threshold_ms: int; script_json: str; script_path: str | None;
      feedback_status: FeedbackStatus; feedback_json: str | None; feedback_error: str | None; feedback_model: str | None
  @dataclass(frozen=True)
  class Segment: id: int; session_id: int; slide_n: int; part: int; client_started_ms: int | None;
      client_ended_ms: int | None; raw_wav_path: str; wav_path: str; sample_rate: int; duration_ms: int;
      capture_meta: str; analysis_status: AnalysisStatus; analysis_error: str | None;
      asr_words_json: str | None; nuclei_json: str | None
  def connect(path: Path | str) -> sqlite3.Connection          # open_connection + executescript(SCHEMA)
  def create_session(conn, *, pause_threshold_ms: int, script_json: str, script_path: str | None, language: str = "pt") -> int
  def get_session(conn, session_id: int) -> RehearsalSession | None
  def list_sessions(conn) -> list[RehearsalSession]              # newest first
  def set_session_status(conn, session_id: int, status: SessionStatus) -> None   # sets finished_at when leaving "recording"
  def set_feedback(conn, session_id: int, status: FeedbackStatus, *, feedback_json: str | None = None, error: str | None = None, model: str | None = None) -> None
  def next_part(conn, session_id: int, slide_n: int) -> int        # 1 + max(part) for that slide, 1 when none
  def create_segment(conn, *, session_id, slide_n, part, client_started_ms, client_ended_ms, raw_wav_path, wav_path, sample_rate, duration_ms, capture_meta) -> int
  def get_segment(conn, segment_id: int) -> Segment | None
  def list_segments(conn, session_id: int) -> list[Segment]        # ordered by slide_n, part
  def set_segment_analysis(conn, segment_id: int, status: AnalysisStatus, error: str | None = None, *, asr_words_json: str | None = None, nuclei_json: str | None = None) -> None
  def replace_intervals(conn, segment_id: int, intervals: list[Interval]) -> None
  def get_intervals(conn, segment_id: int) -> list[Interval]
  def unfinished_segment_ids(conn) -> list[int]                    # status in (pending, running)
  ```
  Schema exactly as the spec's three tables, `CHECK` constraints on the three status columns, `UNIQUE(session_id, slide_n, part)`, foreign keys with `ON DELETE CASCADE`, `started_at`/`finished_at` ISO strings via `datetime.now().isoformat(timespec="seconds")`.

- [ ] **Step 1: Write failing tests** (`tmp_path / "rehearsal.db"`): session create/get round trip with defaults (`status == "recording"`, `feedback_status == "none"`, `language == "pt"`); `set_session_status(..., "finished")` fills `finished_at`; `next_part` is 1 then 2; `UNIQUE` violation on a duplicate part raises `sqlite3.IntegrityError`; intervals round trip preserves order and kinds; `unfinished_segment_ids` lists pending and running only; `connect` is idempotent on an existing file.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement `db.py`.** Row → dataclass via a `_session(row)` / `_segment(row)` helper, `conn.row_factory = sqlite3.Row` is already set by `open_connection` (verify; if not, set it locally).
- [ ] **Step 4: Run** → PASS; ruff, mypy clean.
- [ ] **Step 5: Commit** `rehearsal: own sqlite schema for sessions, segments and intervals`.

---

### Task 4: Service — start, segments, deferred analysis, finish

**Files:**
- Create: `src/loquor/rehearsal/service.py`, `tests/test_rehearsal_service.py`
- Modify: `src/loquor/asr.py` (a `threading.Lock` around `CrisperWhisperTranscriber.transcribe`)

**Interfaces:**
- Consumes: Task 1 (`parse_script`, `script_to_json`), Task 3 (all `db` functions), `loquor.audio.capture.verify_capture_settings`, `loquor.audio.normalize.normalize_to_analysis_wav`, `loquor.audio.vad.detect_intervals`, `loquor.audio.syllable_nuclei.detect_syllable_nuclei`, `loquor.asr.transcribe_words`, `loquor.game.worker.words_to_json`, `loquor.analysis_queue.AnalysisQueue`, and Task 6's `FeedbackProvider` (declare the Protocol here in Task 4 inside `feedback.py` as a stub: `class FeedbackProvider(Protocol): name: str; def assess(self, request: "FeedbackRequest") -> "Feedback": ...` plus `class NoFeedback` whose `assess` raises `FeedbackUnavailable("Nenhum parecer configurado.")`; Task 6 fills in the rest).
- Produces:
  ```python
  MAX_UPLOAD_BYTES = 64 * 1024 * 1024
  MIN_SPEECH_MS = 100
  class RehearsalNotFound(Exception); class RehearsalConflict(Exception); class UploadTooLarge(Exception)
  class ScriptUnavailable(Exception)   # path unset or file missing/unparseable; message is user-facing
  @dataclass(frozen=True)
  class SegmentReceipt: segment_id: int; slide_n: int; part: int; duration_ms: int; verification: CaptureVerification
  class RehearsalService:
      def __init__(self, *, db_path: Path, recordings_dir: Path, script_path: Path | None,
                   get_transcriber: Callable[[], Transcriber], queue: AnalysisQueue, feedback: FeedbackProvider) -> None
      def load_script(self) -> Script                       # fresh read + parse; ScriptUnavailable on failure
      def start(self, conn, pause_threshold_ms: int) -> int  # snapshot script_json + script_path
      def submit_segment(self, conn, session_id: int, audio: bytes, capture_settings: dict[str, Any],
                         slide_n: int, client_started_ms: int | None, client_ended_ms: int | None) -> SegmentReceipt
      def analyze_segment(self, segment_id: int) -> None     # worker job; own connection; never raises
      def finish(self, conn, session_id: int) -> None        # status finished; feedback pending; queue request_feedback
      def abandon(self, conn, session_id: int) -> None
      def retry_feedback(self, conn, session_id: int) -> None  # only when status is failed/unavailable
      def request_feedback(self, session_id: int) -> None    # worker job; own connection; never raises
      def requeue_unfinished(self, conn) -> int
  ```
  `submit_segment`: 409 conditions → `RehearsalConflict` when the session is not `recording` or `slide_n` is outside `1..len(slides)`; `UploadTooLarge` over the limit; then verify → write `{uuid}.raw.wav` → normalise to `{uuid}.wav` → `detect_intervals` → `next_part` → `create_segment` + `replace_intervals` inside one `transaction` → `queue.submit(lambda: self.analyze_segment(id))`.
  `analyze_segment`: status `running`; speech ms = sum of speech intervals; words = `transcribe_words(get_transcriber(), wav, "pt")` when speech ≥ `MIN_SPEECH_MS` else `[]`; nuclei = `detect_syllable_nuclei(wav)` (wrap in try: on failure store `[]` and keep going); store `asr_words_json=words_to_json(words)`, `nuclei_json=json.dumps(nuclei)`; `done`, or `failed` with `f"{type(e).__name__}: {e}"`.
  `request_feedback`: build the `FeedbackRequest` from the session's script snapshot and segments (Task 6 defines the builder `build_feedback_request(script, segments_by_slide) -> FeedbackRequest`; in this task call a module-level function `self._build_request` that Task 6 replaces, or import lazily); on `FeedbackUnavailable` → status `unavailable` with the message; on `FeedbackFailed` → `failed`; on success `done` with `feedback_json`.

- [ ] **Step 1: Add the ASR lock**: in `asr.py`, a module-level `_TRANSCRIBE_LOCK = threading.Lock()` held inside `CrisperWhisperTranscriber.transcribe`. No test; existing suite must stay green.
- [ ] **Step 2: Write failing tests** with `FakeTranscriber`, `InlineAnalysisQueue`, `ManualAnalysisQueue` (from `tests/fakes.py`), the `_wav_bytes` helper copied from `tests/test_api.py` into `tests/fakes.py` as `wav_bytes(seconds, sample_rate)` (and `test_api.py` importing it), a fixture script file written to `tmp_path`, and a `FakeFeedback` recording calls and returning a canned `Feedback` (or raising):
  ```python
  def test_start_snapshots_the_script_and_defaults()         # session.script_json parses to 4 slides; status recording
  def test_session_keeps_its_own_script_snapshot()           # edit the file after start; get_session still 4 slides, load_script sees 5
  def test_start_without_script_path_raises_script_unavailable()
  def test_submit_segment_stores_wav_intervals_and_queues_analysis()   # ManualAnalysisQueue: status pending until drain; then done; words json present
  def test_parts_increment_within_a_slide()                  # two submits for slide 3 → parts 1, 2
  def test_silent_segment_is_analysed_as_no_words()          # wav of 0.3 s silence (zeros) → done, asr_words_json == "[]", FakeTranscriber not called
  def test_submit_after_finish_is_a_conflict()
  def test_submit_out_of_range_slide_is_a_conflict()
  def test_upload_over_limit_is_rejected()                   # bytes(MAX_UPLOAD_BYTES + 1)
  def test_analysis_failure_is_recorded_not_raised()         # transcriber that raises → status failed, error text contains the class name
  def test_finish_queues_feedback_after_segments_and_stores_result()   # ManualAnalysisQueue: order of jobs; feedback_status pending → done
  def test_feedback_unavailable_is_recorded()                # FakeFeedback raising FeedbackUnavailable → status unavailable
  def test_retry_feedback_only_from_failed_or_unavailable()
  def test_requeue_unfinished_resubmits_pending_segments()
  ```
- [ ] **Step 3: Run** → FAIL.
- [ ] **Step 4: Implement `service.py`** (and the `feedback.py` stub with `FeedbackProvider`, `NoFeedback`, `FeedbackUnavailable`, `FeedbackFailed`, and placeholder dataclasses `FeedbackRequest`, `Feedback` that Task 6 completes; keep them minimal: `FeedbackRequest(slides: list[FeedbackSlide])`, `FeedbackSlide(n, title, target_s, actual_s, script_text, transcript: str | None, status: Literal["spoken","no_speech","skipped","failed"])`, `Feedback(overall: FeedbackOverall, slides: list[FeedbackSlideVerdict])`).
- [ ] **Step 5: Run** → PASS; full suite, ruff, mypy clean.
- [ ] **Step 6: Commit** `rehearsal: service with per-slide segments, deferred pt asr and feedback job`.

---

### Task 5: Metrics and report

**Files:**
- Create: `src/loquor/rehearsal/metrics.py`, `src/loquor/rehearsal/report.py`, `tests/test_rehearsal_metrics.py`, `tests/test_rehearsal_report.py`

**Interfaces:**
- Consumes: `loquor.metrics.acoustic` (`pauses`, `pause_stats`, `PauseStats`, `phonation_time_ratio`, `acoustic_articulation_rate`, `trim_edge_silence`, `speaking_window_ms`), Task 3's `Segment`, Task 1's `Script`, `loquor.game.worker.words_from_json`.
- Produces (`metrics.py`, pure):
  ```python
  SKIPPED_MAX_MS = 2000
  LONG_PAUSE_MS = 2000
  CRUTCH_WORDS = ("né", "tipo", "basicamente", "então", "assim", "ok")
  CRUTCH_CAVEAT = "Contagem estimada: o reconhecedor pode omitir hesitações e muletas."
  CALIBRATION_WPM = 120
  @dataclass(frozen=True)
  class SlidePart: duration_ms: int; intervals: list[Interval]; words: list[TranscriptWord]; nuclei_count: int; analysed: bool
  @dataclass(frozen=True)
  class SlideMetrics: n: int; target_s: int; actual_s: float; delta_s: float; words_scripted: int; words_spoken: int;
      wpm_total: float | None; wpm_speaking: float | None; spoken_ratio: float | None; phonation_ratio: float | None;
      articulation_nuclei_per_s: float | None; pauses: PauseStats; long_pauses: list[Interval];
      leading_silence_ms: int; trailing_silence_ms: int; skipped: bool; analysed: bool
  @dataclass(frozen=True)
  class CheckpointRow: slide_n: int; planned_s: int; actual_s: float; delta_s: float
  @dataclass(frozen=True)
  class Totals: target_s: int; actual_s: float; delta_s: float; words_scripted: int; words_spoken: int;
      wpm_total: float | None; phonation_ratio: float | None; pauses: PauseStats; crutch_words: dict[str, int]; crutch_caveat: str
  def slide_metrics(slide: ScriptSlide, parts: list[SlidePart], threshold_ms: int) -> SlideMetrics
  def checkpoint_rows(script: Script, slides: list[SlideMetrics]) -> list[CheckpointRow]   # actual = sum of actual_s of slides before slide_n
  def totals(script: Script, slides: list[SlideMetrics], threshold_ms: int, all_words: list[str]) -> Totals
  def crutch_counts(words: list[str]) -> dict[str, int]      # lower-cased, punctuation stripped, only words present
  ```
  Rules: `actual_s` = sum of part durations / 1000; `wpm_total = words_spoken / (actual_s/60)` when `actual_s > 0`; `wpm_speaking` uses `speaking_window_ms` summed over parts; pause stats computed on each part's `trim_edge_silence(intervals)` and merged by summing counts/totals/histograms (`PauseStats` rebuilt, `per_minute` over the summed trimmed window); `leading_silence_ms` = first interval of the first part when silence, `trailing_silence_ms` = last interval of the last part when silence; `skipped = actual_s*1000 < SKIPPED_MAX_MS and no speech interval`; `long_pauses` = pauses ≥ `LONG_PAUSE_MS` with timestamps offset by preceding parts' durations; `Totals.pauses` and `phonation_ratio` are ratios of sums across slides (not means).
- Produces (`report.py`):
  ```python
  @dataclass(frozen=True)
  class SlideReport: metrics: SlideMetrics; title: str; transcript: str | None; analysis_status: AnalysisStatus;
      timeline: list[Interval]   # all parts concatenated, offset, for timelineHtml
  @dataclass(frozen=True)
  class RehearsalReport: session_id: int; started_at: str; finished_at: str | None; status: SessionStatus;
      threshold_ms: int; analysis_pending: int; slides: list[SlideReport]; checkpoints: list[CheckpointRow];
      totals: Totals; feedback_status: FeedbackStatus; feedback: dict[str, Any] | None; feedback_error: str | None; feedback_model: str | None
  def build_report(session: RehearsalSession, segments: list[Segment], intervals_of: Callable[[int], list[Interval]], threshold_ms: int) -> RehearsalReport
  def report_json(report: RehearsalReport) -> dict[str, Any]     # dataclasses.asdict, Interval as {kind,start_ms,end_ms}
  def session_summary(session: RehearsalSession, segments: list[Segment]) -> dict[str, Any]  # id, started_at, status, total_actual_s, total_target_s, slides_recorded
  ```

- [ ] **Step 1: Write failing metrics tests** on hand-built intervals (`Interval("silence",0,300)`, `Interval("speech",300,2300)`, …):
  ```python
  def test_actual_and_delta_against_target()
  def test_wpm_total_uses_whole_slide_time()            # 100 words over 50 s → 120.0
  def test_pause_stats_ignore_edge_silence_of_each_part()
  def test_long_pauses_are_offset_by_earlier_parts()
  def test_slide_under_two_seconds_without_speech_is_skipped()
  def test_unanalysed_slide_has_no_word_metrics_but_has_time()   # analysed False → wpm None, actual_s set
  def test_checkpoint_rows_accumulate_slides_before_the_divider()
  def test_totals_are_ratios_of_sums_not_means()
  def test_crutch_counts_normalise_case_and_punctuation()        # ["Né,", "então", "tipo", "TIPO"] → {"né":1,"então":1,"tipo":2}
  ```
  And report tests: `build_report` with two slides of fake segments (one pending) → `analysis_pending == 1`, timeline offsets, `transcript` None for pending; `report_json` is JSON-serialisable; `session_summary` totals.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** both modules.
- [ ] **Step 4: Run** → PASS; ruff, mypy clean.
- [ ] **Step 5: Commit** `rehearsal: pure cadence metrics per slide and pooled, checkpoint table, report builder`.

---

### Task 6: Discourse feedback through `claude -p` (opus)

**Files:**
- Modify: `src/loquor/rehearsal/feedback.py` (complete the Task 4 stub), `src/loquor/rehearsal/service.py` (use `build_feedback_request`)
- Create: `tests/test_rehearsal_feedback.py`

**Interfaces:**
- Consumes: Task 2's `run_structured`, `unavailable_reason`, `CliUnavailable`, `CliFailed`; Task 4's `FeedbackSlide`, `FeedbackRequest`.
- Produces:
  ```python
  DEFAULT_MODEL = "opus"
  TIMEOUT_SECONDS = 300
  FEEDBACK_SCHEMA: dict[str, Any]   # closed: {overall:{strengths:[str],issues:[str],suggestions:[str]}, slides:[{n:int, coverage:enum, missed_points:[str], digressions:[str], note:str}]}, all required, additionalProperties False
  Coverage = Literal["completa", "parcial", "omitida"]
  @dataclass(frozen=True) class FeedbackOverall: strengths: list[str]; issues: list[str]; suggestions: list[str]
  @dataclass(frozen=True) class FeedbackSlideVerdict: n: int; coverage: Coverage; missed_points: list[str]; digressions: list[str]; note: str
  @dataclass(frozen=True) class Feedback: overall: FeedbackOverall; slides: list[FeedbackSlideVerdict]
  def system_prompt() -> str                                   # Portuguese coach rules (spec), fixed string
  def feedback_request_text(request: FeedbackRequest) -> str   # per slide: "S<n> — <title> (planejado m:ss, falado m:ss)\nROTEIRO:\n…\nTRANSCRIÇÃO:\n…" with (sem fala)/(pulado)/(transcrição falhou); '<' '>' → '‹' '›'
  def build_feedback_request(script: Script, parts_by_slide: dict[int, list[Segment]]) -> FeedbackRequest
  def parse_feedback(raw: dict[str, Any]) -> Feedback          # pydantic extra="forbid"; ValidationError → FeedbackFailed
  def feedback_to_json(f: Feedback) -> str
  class ClaudeFeedback:
      def __init__(self, model: str | None = None, binary: str = "claude", runner: Runner = subprocess.run) -> None
      name: str   # f"claude-code:{model}"
      def unavailable_reason(self) -> str | None
      def assess(self, request: FeedbackRequest) -> Feedback   # CliUnavailable → FeedbackUnavailable, CliFailed → FeedbackFailed
  def feedback_from_env(env: Mapping[str, str]) -> FeedbackProvider   # LOQUOR_REHEARSAL_FEEDBACK: unset/"claude" → ClaudeFeedback(env.get("LOQUOR_REHEARSAL_MODEL")), "" → NoFeedback(); else ValueError
  ```

- [ ] **Step 1: Write failing tests** with `FakeClaude` from `tests/fakes.py`:
  ```python
  def test_request_text_lists_every_slide_with_times_and_statuses()   # "(planejado 1:35, falado 1:50)", "(pulado)", "(sem fala)"
  def test_request_text_sanitises_angle_brackets()
  def test_argv_matches_the_shared_recipe_and_uses_opus_by_default()
  def test_structured_reply_is_parsed()
  def test_unknown_field_in_reply_is_a_failure()        # extra key → FeedbackFailed
  def test_unavailable_cli_marks_feedback_unavailable() # FakeClaude(raises=FileNotFoundError) → FeedbackUnavailable
  def test_feedback_from_env_variants()
  def test_build_request_marks_skipped_no_speech_and_failed_slides()
  ```
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement**, then point `service.request_feedback` at `build_feedback_request`.
- [ ] **Step 4: Run** full suite → PASS; ruff, mypy clean.
- [ ] **Step 5: Commit** `rehearsal: discourse feedback via claude -p, structured per-slide coverage`.

---

### Task 7: Routes and app wiring

**Files:**
- Create: `src/loquor/rehearsal/routes.py`, `tests/test_rehearsal_api.py`
- Modify: `src/loquor/app.py` (`create_app` params + mounts), `src/loquor/main.py` (env docs + wiring), `frontend/vite.config.ts` (proxy `/rehearsal-deck`)

**Interfaces:**
- Consumes: Task 4's `RehearsalService` and exceptions, Task 5's `build_report`, `report_json`, `session_summary`, Task 6's `feedback_from_env`.
- Produces: `def build_router(service: RehearsalService) -> APIRouter` (prefix `/api/rehearsal`), and in `create_app` the new keyword parameters `rehearsal_script: Path | None = None`, `rehearsal_deck: Path | None = None`, `rehearsal_feedback: FeedbackProvider | None = None`. The service gets `db_path=data_dir / "rehearsal.db"`, `recordings_dir=data_dir / "rehearsal-recordings"`, the app's `queue` and `get_transcriber`. A `Depends` that opens `request.app.state.rehearsal_db` (connected once in `create_app`, closed in lifespan); `service.requeue_unfinished(app.state.rehearsal_db)` runs once at startup, as the game does. `main.py` reads `LOQUOR_REHEARSAL_SCRIPT`, `LOQUOR_REHEARSAL_DECK`, passes `feedback_from_env(os.environ)`, and documents the three env vars plus `LOQUOR_REHEARSAL_MODEL` in its docstring.
  Routes and status codes:
  - `GET /api/rehearsal/script` → `{title, slides:[{n,title,target_s,text,word_count}], checkpoints:[{slide_n,at_s}], total_target_s}`; 404 `{"detail": <ScriptUnavailable message>}`.
  - `POST /api/rehearsal/sessions` body `{pause_threshold_ms: int = 250}` → 201 `{id, script}`; 404 on `ScriptUnavailable`.
  - `POST /api/rehearsal/sessions/{id}/segments` multipart `audio`, `capture_meta` (JSON string), `segment_meta` (JSON `{slide_n:int, client_started_ms:int|null, client_ended_ms:int|null}`) → 201 `{segment_id, slide_n, part, duration_ms, capture_verification:{ok, problems}}`; 404 / 409 / 413.
  - `POST /api/rehearsal/sessions/{id}/finish` → `{id, status:"finished"}`; 409 if not recording.
  - `POST /api/rehearsal/sessions/{id}/abandon` → `{id, status:"abandoned"}`.
  - `POST /api/rehearsal/sessions/{id}/feedback/retry` → `{id, feedback_status:"pending"}`; 409 otherwise.
  - `GET /api/rehearsal/sessions` → `[session_summary…]`.
  - `GET /api/rehearsal/sessions/{id}/report?threshold_ms=` → `report_json`; 404.
  - When `rehearsal_deck` is set: `app.mount("/rehearsal-deck", StaticFiles(directory=rehearsal_deck, html=True), name="rehearsal-deck")` **before** the `/` frontend mount.

- [ ] **Step 1: Write failing httpx tests** (`create_app(tmp_path, transcriber=FakeTranscriber(), analysis_queue=InlineAnalysisQueue(), rehearsal_script=<fixture copy>, rehearsal_deck=<tmp dir with index.html>, rehearsal_feedback=FakeFeedback())`):
  ```python
  def test_script_endpoint_returns_parsed_blocks()
  def test_script_endpoint_404_when_unconfigured()
  def test_full_take_through_the_api()            # create, 3 segments (slide 1, 2, 2 as parts), finish → report has analysis_pending 0, slides[1].metrics.actual_s == sum, feedback done
  def test_report_is_served_while_feedback_is_pending_or_unavailable()   # NoFeedback → feedback_status "unavailable", 200
  def test_segment_conflicts_and_limits()         # 409 after finish, 409 slide 99, 413 oversize (patch MAX_UPLOAD_BYTES small)
  def test_rehearsal_never_touches_the_drill_database()   # SELECT count(*) FROM sessions in loquor.db is 0 after a take
  def test_deck_is_served_when_configured()       # GET /rehearsal-deck/index.html 200
  def test_sessions_list_has_totals()
  ```
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** router, wiring, Vite proxy entry `"/rehearsal-deck": "http://127.0.0.1:8000"`.
- [ ] **Step 4: Run** full suite → PASS; ruff, mypy clean; `cd frontend && npm run build` still green.
- [ ] **Step 5: Commit** `rehearsal: api routes, own database and deck mount wired into the app`.

---

### Task 8: Frontend — recorder cut and phase machine

**Files:**
- Modify: `frontend/src/recorder.ts`
- Create: `frontend/src/recorder.test.ts`, `frontend/src/rehearsalPhase.ts`, `frontend/src/rehearsalPhase.test.ts`

**Interfaces:**
- Produces:
  ```ts
  // recorder.ts additions
  export class PcmRecorder {
    /** Encodes what has been captured since start()/last cut() and keeps recording. */
    cut(): Blob;                       // throws "recorder not started" when no context
    /** @internal test seam */
    protected pushChunk(chunk: Float32Array): void;
  }
  // rehearsalPhase.ts
  export type RehearsalPhase = "idle" | "ready" | "recording" | "paused" | "finishing" | "done" | "error";
  export interface RehearsalState { phase: RehearsalPhase; slide: number; part: number; totalSlides: number; error: string | null }
  export type RehearsalEvent =
    | { type: "LOADED"; totalSlides: number } | { type: "START" } | { type: "NEXT" } | { type: "PAUSE" } | { type: "RESUME" }
    | { type: "FINISH" } | { type: "FINISHED" } | { type: "FAIL"; error: string } | { type: "RESET" };
  export const initialRehearsalState: RehearsalState;
  export function transition(state: RehearsalState, event: RehearsalEvent): RehearsalState;
  ```
  Rules: `idle --LOADED--> ready`; `ready --START--> recording(slide 1, part 1)`; `recording --NEXT-->` slide+1 part 1, or `finishing` when slide === totalSlides; `recording --PAUSE--> paused`; `paused --RESUME--> recording` with part+1; `recording|paused --FINISH--> finishing`; `finishing --FINISHED--> done`; `FAIL` from any non-idle phase → `error`; `RESET` → initial. Unknown events return the same object.

- [ ] **Step 1: Write failing tests**: `recorder.test.ts` subclasses `PcmRecorder` to call `pushChunk` without an AudioContext (the test needs `cut()` to read `sampleRate` from a protected field set by `start()`; make `sampleRate` a protected property defaulting to 48000 and set in `start()`), checks `cut()` returns a WAV blob whose byte length is 44 + 2·samples and that a second `cut()` after no chunks is 44 bytes. `rehearsalPhase.test.ts` covers each rule above, including `NEXT` on the last slide → `finishing` and part increments on resume.
- [ ] **Step 2: Run** `cd frontend && npm test` → FAIL.
- [ ] **Step 3: Implement.** `cut()` = the concatenation + `encodeWav` body of `stop()`, without closing; `stop()` = `cut()` then close.
- [ ] **Step 4: Run** → PASS; `npm run build` green.
- [ ] **Step 5: Commit** `frontend: recorder cut() for per-slide segments; rehearsal phase machine`.

---

### Task 9: Frontend — rehearsal view (opus)

**Files:**
- Create: `frontend/src/rehearsalApi.ts`, `frontend/src/uploadQueue.ts`, `frontend/src/uploadQueue.test.ts`, `frontend/src/rehearsal.ts`
- Modify: `frontend/index.html` (nav link + section), `frontend/src/main.ts` (routing), `frontend/src/styles.css` (`.rehearsal` block)

**Interfaces:**
- Consumes: Task 7's routes; Task 8's `PcmRecorder.cut`, `transition`; `openMic/closeMic` (`capture.ts`); `escapeHtml` (`ui.ts`).
- Produces:
  ```ts
  // rehearsalApi.ts — mirrors Task 7 JSON shapes
  export interface ScriptSlide { n: number; title: string; target_s: number; text: string; word_count: number }
  export interface Script { title: string; slides: ScriptSlide[]; checkpoints: { slide_n: number; at_s: number }[]; total_target_s: number }
  export async function getScript(): Promise<Script>
  export async function createRehearsal(pauseThresholdMs?: number): Promise<{ id: number; script: Script }>
  export async function uploadSegment(sessionId: number, wav: Blob, settings: MediaTrackSettings, meta: { slide_n: number; client_started_ms: number | null; client_ended_ms: number | null }): Promise<{ segment_id: number; part: number }>
  export async function finishRehearsal(sessionId: number): Promise<void>
  export async function abandonRehearsal(sessionId: number): Promise<void>
  export async function retryFeedback(sessionId: number): Promise<void>
  export async function listRehearsals(): Promise<RehearsalSummary[]>
  export async function getRehearsalReport(sessionId: number, thresholdMs?: number): Promise<RehearsalReport>   // types in Task 10's file; declare here
  // uploadQueue.ts — sequential, retrying, never blocks the caller
  export class UploadQueue {
    constructor(send: (item: UploadItem) => Promise<void>, opts?: { retries?: number; delayMs?: number });
    push(item: UploadItem): void;
    /** Resolves when everything pushed so far has been sent or given up on. */
    drain(): Promise<{ failed: UploadItem[] }>;
    onStatus?: (pending: number, failed: number) => void;
  }
  export interface UploadItem { slide: number; part: number; blob: Blob; startedMs: number | null; endedMs: number | null }
  // rehearsal.ts
  export interface RehearsalViewHandle { show(reportId?: number): void; hide(): void; isBusy(): boolean }
  export function initRehearsal(): RehearsalViewHandle
  ```
  View behaviour: on `show()` with no report id, load the script (error → message with the env var name), render slide 1's text, open the mic and show the capture verification problems if any, set the iframe `src` to `/rehearsal-deck/index.html?hash=false` (iframe has `pointer-events:none`, `tabindex="-1"`). Keys on `window` while the section is visible: Space (start / pause / resume), ArrowRight (next), Escape twice within 2 s (finish). On each slide change: `postMessage(JSON.stringify({method:"slide", args:[n-1, 0]}), "*")` to the iframe. On NEXT/PAUSE/FINISH: `recorder.cut()` → `queue.push(...)`. Clock: `mm:ss` of elapsed recording time, excludes paused time, updated every 500 ms. Status line: "enviando k", "falhou k" from `onStatus`. Finish: `drain()`, then `finishRehearsal`, `closeMic`, `location.hash = "#rehearsal-report=<id>"`. `hide()` while recording abandons the session and closes the mic. Script pane: `<h2>S<n> — <title></h2>` and the text as paragraphs, scrolled to top on each slide.
  `main.ts`: `#rehearsal` and `#rehearsal-report=(\d+)` branches before the drill fallback; the game and drill sections hidden; nav link `Ensaio`.

- [ ] **Step 1: Write failing `uploadQueue.test.ts`**: `sends in order`, `retries a failed upload and keeps order` (send fails once then succeeds; `retries: 3, delayMs: 0`), `drain reports items that exhausted retries`, `onStatus reports pending and failed counts`.
- [ ] **Step 2: Run** → FAIL. Implement `uploadQueue.ts` → PASS.
- [ ] **Step 3: Implement** `rehearsalApi.ts`, `rehearsal.ts`, the HTML section (ids: `rehearsal`, `rehearsal-setup`, `rehearsal-start`, `rehearsal-take`, `rehearsal-script`, `rehearsal-deck`, `rehearsal-clock`, `rehearsal-status`, `rehearsal-finish`, `rehearsal-report`), the routing in `main.ts`, the styles (two-column grid 55/45, stacks under 1020 px; script text `Georgia, serif` 1.35 rem, line-height 1.6; paused state dims the deck and shows "Pausado").
- [ ] **Step 4: Verify** `npm test && npm run build` green; run the backend with the owner's env vars (see spec Acceptance), open `#rehearsal`, press Space, → three times, Space twice, Esc twice; confirm segments appear in `rehearsal.db` with parts 1,1,1,2 and the deck followed.
- [ ] **Step 5: Commit** `frontend: rehearsal view with per-slide capture, deck iframe driver, pause and upload queue`.

---

### Task 10: Frontend — report view and sessions list

**Files:**
- Create: `frontend/src/rehearsalReport.ts`, `frontend/src/rehearsalReport.test.ts`
- Modify: `frontend/src/rehearsal.ts` (report branch of `show`), `frontend/src/rehearsalApi.ts` (types), `frontend/src/styles.css`

**Interfaces:**
- Consumes: `timelineHtml` (`speaking.ts`, `pause_locations: []`), `escapeHtml`, Task 7's report JSON.
- Produces: `export function renderRehearsalReport(container: HTMLElement, report: RehearsalReport, actions: { retryFeedback: () => void }): void`, pure HTML string builders exported for tests: `totalsHtml(report)`, `checkpointsHtml(report)`, `slidesHtml(report)`, `feedbackHtml(report)`; `export function formatClock(seconds: number): string` ("m:ss", negative deltas as "−0:12").

- [ ] **Step 1: Write failing tests** (string-level, Node environment): `formatClock(85) === "1:25"`, delta formatting with sign; `checkpointsHtml` marks a row over by more than 60 s with class `late`; `slidesHtml` shows "pulado" for skipped and "sem transcrição" for a failed analysis; `feedbackHtml` renders pending / unavailable with a retry button / done with coverage badges `completa|parcial|omitida`.
- [ ] **Step 2: Run** → FAIL. Implement → PASS.
- [ ] **Step 3: Wire** `show(reportId)`: fetch report, render, poll every 2 s while `analysis_pending > 0` or `feedback_status === "pending"`, stop polling on hide; sessions list on the setup panel (`listRehearsals`, each row links to `#rehearsal-report=<id>`); the setup panel also shows the script's total ⏱ and checkpoint count.
- [ ] **Step 4: Verify** `npm test && npm run build`; open a finished take's report in the browser.
- [ ] **Step 5: Commit** `frontend: rehearsal report with cadence tables, timelines and discourse feedback; sessions list`.

---

### Task 11: Playwright UI spec

**Files:**
- Create: `frontend/e2e/rehearsal.spec.ts`
- Modify: `frontend/playwright.ui.config.ts` (`testMatch` += `"rehearsal.spec.ts"`)

- [ ] **Step 1: Write the spec** with a `mock(page)` that routes `**/api/rehearsal/**` (script with 3 slides; `POST /sessions` → `{id: 9, script}`; segments → increment part per slide and record `segment_meta`; finish; report with `analysis_pending: 0`, two spoken slides and one skipped, `feedback_status: "done"`) and `**/rehearsal-deck/**` → a minimal HTML page that echoes received postMessages into `document.title`. Tests:
  - `the fake microphone guard` (same as game.spec).
  - `a full take: start, three slides, pause once, finish, report`: press Space, ArrowRight ×2, Space, Space, ArrowRight → expect uploads with `slide_n` 1, 2, 2 (parts 1, 2), 3; URL becomes `#rehearsal-report=9`; report shows "pulado" once and the coverage badges.
  - `arrow keys after clicking the deck still advance`: click at the iframe's box centre, press ArrowRight, expect the script heading to change.
  - `the deck follows the slide`: after ArrowRight, the iframe's title contains `"slide"` with `[1,0]`.
- [ ] **Step 2: Run** `cd frontend && npm run test:ui` → PASS.
- [ ] **Step 3: Commit** `frontend: rehearsal ui spec with mocked api and deck`.

---

### Task 12: Docs

**Files:**
- Modify: `CLAUDE.md`, `README.md` (if it lists commands)

- [ ] **Step 1: CLAUDE.md**: under "What this is" one sentence: rehearsal is a fourth view (pt-BR dissertation defense practice) with its own `rehearsal.db` and routes, no shared axis with the three modes, discourse feedback through the same `claude -p` recipe. In Commands, the run line with `LOQUOR_REHEARSAL_SCRIPT=… LOQUOR_REHEARSAL_DECK=…`. In Milestones, `**R1** — Rehearsal view: per-slide capture, pt cadence metrics, claude -p discourse feedback. *Done.*`.
- [ ] **Step 2: Commit** `docs: rehearsal view in claude.md and commands`.
- [ ] **Step 3: Whole-branch review** with `superpowers:requesting-code-review`, then the acceptance run from the spec with the owner's real script and deck.
