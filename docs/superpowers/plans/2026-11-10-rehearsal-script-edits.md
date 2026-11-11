# Rehearsal Script Edits Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the owner edit the current slide's script text while a take is paused, keep that living script in `rehearsal.db` across takes, download it as the original `.md`, and show before/final/spoken per slide with two extra acoustic fluency numbers in the report.

**Architecture:** The seed `.md` is read once into `rehearsal_scripts`; every saved edit is a row in `rehearsal_slide_edits`; "current script" and "final script of a session" are pure functions over the parsed seed plus edits (`apply_texts`). The download re-renders only edited blocks into the seed bytes. The frontend gains an `editing` phase and sends edits through the same sequential upload queue as the audio parts.

**Tech Stack:** Python 3.12 / FastAPI / SQLite (pytest, ruff, mypy); TypeScript / Vite (vitest, Playwright UI config with mocked API).

**Spec:** `docs/superpowers/specs/2026-11-10-rehearsal-script-edits-design.md` (read it first; its "Calls made after the builder check" section binds too).

## Global Constraints

- Rehearsal code only: `src/loquor/rehearsal/`, `frontend/src/rehearsal*.ts`, `frontend/src/uploadQueue.ts`, `frontend/index.html`, `frontend/src/styles.css`, `frontend/e2e/rehearsal.spec.ts`, their tests, CLAUDE.md. Never `loquor.db`, never the drill/game routes.
- Portuguese copy hard-coded in the rehearsal frontend files, never in `i18n.ts`.
- The seed `.md` is read only when no working copy exists for its resolved path; never written.
- Existing `rehearsal.db` files keep working: `CREATE TABLE IF NOT EXISTS` plus one `ALTER TABLE ... ADD COLUMN script_id` guarded by `PRAGMA table_info`.
- Pure metric functions; pooled numbers are ratios of sums.
- Commit style: lowercase imperative subject, no trailers, no attribution lines.
- After every task: `uv run pytest && uv run ruff check . && uv run mypy` (backend tasks) or `cd frontend && npm test && npm run build` (frontend tasks); Task 10 also `npm run test:ui`.

## Review Focus

1. A blank or whitespace-only textarea on Esc: nothing is saved, the previous text stays, the status line says so. Pinned in Task 10 (e2e).
2. A typed line starting with `## ` or equal to `---`: the server refuses with 422 and a Portuguese message; the textarea keeps the text. Pinned in Task 6 (server) and Task 10 (e2e shows the message).
3. Download with no edits is byte-identical to the seed; with edits, unedited blocks are byte-identical and the whole file parses back to the current script. Pinned in Task 1.
4. Pausing the same slide twice: the second textarea opens on the text saved the first time, and the edit's `part` is 2. Pinned in Task 10 (e2e).
5. An old `rehearsal.db` without `script_id` or the new tables opens, lists sessions and serves reports with before == final. Pinned in Task 2 (migration) and Task 6 (report of a session with `script_id` NULL).

---

### Task 1: Script text rules, `apply_texts`, `render_script`

**Files:**
- Modify: `src/loquor/rehearsal/script.py`
- Test: `tests/test_rehearsal_script.py`

**Interfaces:**
- Produces: `normalize_text(text: str) -> str` (the `_clean_body` rules: strip, drop one edge `"` each side, collapse 3+ newlines to 2; raises `ScriptError` when any line starts with `## ` or, stripped, equals `---`; the message is Portuguese: `"o texto não pode ter linha começando com '## ' nem uma linha '---'"`). `_clean_body` becomes a call to it.
- Produces: `apply_texts(script: Script, texts: Mapping[int, str]) -> Script` (new `Script` with those slides' `text` replaced and `word_count = len(text.split())`; other fields and `total_target_s` unchanged; unknown slide numbers raise `ScriptError`).
- Produces: `render_script(markdown: str, texts: Mapping[int, str]) -> str` (seed markdown with, for each slide in `texts`, the lines after its header up to the next line starting with `## ` or whose strip is `---` replaced by `text + "\n\n"`; everything else byte-for-byte; a header with no body lines gets the same treatment; a slide number not in the markdown raises `ScriptError`).

- [ ] **Step 1: Write the failing tests**

```python
def test_normalize_text_applies_the_body_rules() -> None:
    assert normalize_text('  "Olá.\n\n\n\nTchau."\n') == "Olá.\n\nTchau."

def test_normalize_text_refuses_block_breaking_lines() -> None:
    with pytest.raises(ScriptError):
        normalize_text("Olá\n## S9 — x · ⏱ 0:10")
    with pytest.raises(ScriptError):
        normalize_text("Olá\n---\nTchau")

def test_apply_texts_replaces_text_and_word_count_only() -> None:
    script = parse_script(FIXTURE_TEXT)
    out = apply_texts(script, {2: "Começo agora mesmo."})
    assert out.slides[1].text == "Começo agora mesmo."
    assert out.slides[1].word_count == 3
    assert out.slides[1].target_s == script.slides[1].target_s
    assert out.slides[0] == script.slides[0]
    assert out.total_target_s == script.total_target_s
    with pytest.raises(ScriptError):
        apply_texts(script, {9: "x"})

def test_render_script_without_edits_is_the_seed_bytes() -> None:
    assert render_script(FIXTURE_TEXT, {}) == FIXTURE_TEXT

def test_render_script_rewrites_only_edited_blocks() -> None:
    out = render_script(FIXTURE_TEXT, {3: "Novo corpo.\n\nSegundo parágrafo."})
    assert parse_script(out).slides[2].text == "Novo corpo.\n\nSegundo parágrafo."
    # Unedited blocks keep their bytes, stray quotes included.
    assert '## S1 — Capa · ⏱ 0:30\n"Bom dia a todos.' in out
    assert "# Antecipação de perguntas" in out
    assert parse_script(out) == apply_texts(parse_script(FIXTURE_TEXT), {3: "Novo corpo.\n\nSegundo parágrafo."})

def test_render_script_on_a_block_with_a_leading_blank_line() -> None:
    out = render_script(FIXTURE_TEXT, {2: "Começo."})
    assert "## S2 — Divisor · ⏱ 0:05\nComeço.\n\n## S3" in out
```

(`FIXTURE_TEXT` = `tests/fixtures/rehearsal_script.md` read as utf-8; the file already exists.)

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_rehearsal_script.py -q`
Expected: FAIL with ImportError on the new names.

- [ ] **Step 3: Implement the three functions in `script.py`**

`render_script` walks `markdown.splitlines(keepends=True)`, matches `_HEADER` on each line (strip the newline before matching), and for an edited slide skips the original body lines and emits `text + "\n\n"`. Keep the file's final newline behaviour: if the seed ends without a newline and the last block is edited, the output ends with `"\n\n"` as stated; do not special-case it.

- [ ] **Step 4: Run the tests and the whole backend suite**

Run: `uv run pytest tests/test_rehearsal_script.py -q && uv run pytest -q && uv run ruff check . && uv run mypy`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add src/loquor/rehearsal/script.py tests/test_rehearsal_script.py
git commit -m "rehearsal: text rules, apply_texts and render_script for the living script"
```

---

### Task 2: Schema for the working copy and edits, migration

**Files:**
- Modify: `src/loquor/rehearsal/db.py`
- Test: `tests/test_rehearsal_db.py`

**Interfaces:**
- Produces in `SCHEMA`:
  ```sql
  CREATE TABLE IF NOT EXISTS rehearsal_scripts (
      id INTEGER PRIMARY KEY,
      source_path TEXT NOT NULL UNIQUE,
      markdown TEXT NOT NULL,
      seeded_at TEXT NOT NULL
  );
  CREATE TABLE IF NOT EXISTS rehearsal_slide_edits (
      id INTEGER PRIMARY KEY,
      script_id INTEGER NOT NULL REFERENCES rehearsal_scripts(id) ON DELETE CASCADE,
      session_id INTEGER NOT NULL REFERENCES rehearsal_sessions(id) ON DELETE CASCADE,
      slide_n INTEGER NOT NULL,
      part INTEGER NOT NULL,
      elapsed_ms INTEGER NOT NULL,
      before_text TEXT NOT NULL,
      after_text TEXT NOT NULL,
      created_at TEXT NOT NULL
  );
  CREATE INDEX IF NOT EXISTS idx_rehearsal_slide_edits_script ON rehearsal_slide_edits(script_id, slide_n, id);
  ```
  and `rehearsal_sessions.script_id INTEGER REFERENCES rehearsal_scripts(id)` in the `CREATE TABLE` plus `_migrate(conn)` called from `connect` that adds the column with `ALTER TABLE rehearsal_sessions ADD COLUMN script_id INTEGER REFERENCES rehearsal_scripts(id)` when `PRAGMA table_info(rehearsal_sessions)` lacks it. Order inside `connect`: `executescript(SCHEMA)` first (creates `rehearsal_scripts` so the FK resolves), then `_migrate`.
- Produces: `RehearsalSession.script_id: int | None` (last field; `_session` reads `row["script_id"]`), `create_session(..., script_id: int | None = None)`.
- Produces: `@dataclass(frozen=True) class WorkingScript: id: int; source_path: str; markdown: str; seeded_at: str` and `@dataclass(frozen=True) class SlideEdit: id: int; script_id: int; session_id: int; slide_n: int; part: int; elapsed_ms: int; before_text: str; after_text: str; created_at: str`.
- Produces: `get_working_script(conn, source_path: str) -> WorkingScript | None`, `create_working_script(conn, source_path: str, markdown: str) -> int`, `insert_edit(conn, *, script_id, session_id, slide_n, part, elapsed_ms, before_text, after_text) -> int`, `list_edits(conn, session_id: int) -> list[SlideEdit]` (by id), `latest_texts(conn, script_id: int) -> dict[int, str]` (slide_n → after_text of the highest-id edit per slide, any session).

- [ ] **Step 1: Write the failing tests**

```python
def test_working_script_round_trip(conn):
    assert rdb.get_working_script(conn, "/a.md") is None
    sid = rdb.create_working_script(conn, "/a.md", "# t\n")
    ws = rdb.get_working_script(conn, "/a.md")
    assert ws is not None and ws.id == sid and ws.markdown == "# t\n"

def test_edits_latest_per_slide_across_sessions(conn):
    script_id = rdb.create_working_script(conn, "/a.md", "# t\n")
    s1 = rdb.create_session(conn, pause_threshold_ms=250, script_json="{}", script_path=None, script_id=script_id)
    s2 = rdb.create_session(conn, pause_threshold_ms=250, script_json="{}", script_path=None, script_id=script_id)
    rdb.insert_edit(conn, script_id=script_id, session_id=s1, slide_n=2, part=1, elapsed_ms=1000, before_text="a", after_text="b")
    rdb.insert_edit(conn, script_id=script_id, session_id=s1, slide_n=2, part=2, elapsed_ms=2000, before_text="b", after_text="c")
    rdb.insert_edit(conn, script_id=script_id, session_id=s2, slide_n=1, part=1, elapsed_ms=500, before_text="x", after_text="y")
    assert rdb.latest_texts(conn, script_id) == {1: "y", 2: "c"}
    assert [e.after_text for e in rdb.list_edits(conn, s1)] == ["b", "c"]
    assert rdb.get_session(conn, s1).script_id == script_id

def test_deleting_the_working_script_cascades_its_edits(conn): ...  # count edits == 0 after DELETE FROM rehearsal_scripts

def test_old_database_without_script_id_is_migrated(tmp_path):
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.executescript(OLD_SESSIONS_DDL)  # the previous CREATE TABLE rehearsal_sessions, copied verbatim, without script_id
    raw.execute("INSERT INTO rehearsal_sessions (started_at, pause_threshold_ms, script_json) VALUES ('2026-11-09T10:00:00', 250, '{}')")
    raw.commit(); raw.close()
    conn = rdb.connect(path)
    assert rdb.get_session(conn, 1).script_id is None
    assert "script_id" in {r[1] for r in conn.execute("PRAGMA table_info(rehearsal_sessions)")}
    rdb.connect(path)  # idempotent
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_rehearsal_db.py -q`
Expected: FAIL (missing attributes / columns).

- [ ] **Step 3: Implement the schema, migration, dataclasses and helpers**

- [ ] **Step 4: Run the suite**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy`
Expected: PASS (positional `RehearsalSession(...)` constructions in `tests/test_rehearsal_report.py` and `tests/test_rehearsal_feedback.py` may need the new trailing argument; add it there).

- [ ] **Step 5: Commit**

```bash
git add src/loquor/rehearsal/db.py tests/
git commit -m "rehearsal: working-copy and slide-edit tables, script_id on sessions"
```

---

### Task 3: Service: seed once, current script, edits, final script, download

**Files:**
- Modify: `src/loquor/rehearsal/service.py`
- Test: `tests/test_rehearsal_service.py`

**Interfaces:**
- Consumes: Task 1 (`normalize_text`, `apply_texts`, `render_script`), Task 2 (db helpers).
- Produces: `RehearsalService.working_copy(conn) -> tuple[int, Script]` (resolved `script_path`; `ScriptUnavailable` when unset; if `get_working_script` is None, read the file, `parse_script` it (errors → `ScriptUnavailable` as today), `create_working_script` with the raw text; then return `(id, apply_texts(parse_script(markdown), latest_texts(conn, id)))`. Once seeded, the file is never opened.)
- Produces: `load_script(conn) -> Script` now takes the connection and returns `working_copy(conn)[1]` (update the route in Task 6).
- Produces: `start(conn, pause_threshold_ms)` stores `script_json` of the current script and `script_id`.
- Produces: `@dataclass(frozen=True) class EditReceipt: edit_id: int; slide_n: int; text: str; word_count: int` and `edit_slide(conn, session_id, slide_n, part, elapsed_ms, text) -> EditReceipt`: session must be `recording` (`RehearsalConflict("A sessão não está gravando.")`), `slide_n` in the snapshot (`RehearsalConflict`), `script_id` not None (`RehearsalConflict("Sessão sem roteiro vivo.")`), `text = normalize_text(text)` (`ScriptError` → `InvalidText(Exception)`, new, user-facing message), empty → `InvalidText("O texto não pode ficar vazio.")`, `before_text` = session final text for that slide, equal → `RehearsalConflict("texto igual ao atual")`; `insert_edit`; returns the receipt.
- Produces: `session_final_script(session: db.RehearsalSession, edits: list[db.SlideEdit]) -> Script` (module-level, pure: `apply_texts(script_from_json(session.script_json), {e.slide_n: e.after_text for e in edits})` with edits in id order so the last wins).
- Produces: `download(conn) -> tuple[str, str]` → `(filename, markdown)`: `Path(source_path).name`, `render_script(markdown, latest_texts(conn, id))`.
- Produces: `request_feedback` builds the request from `session_final_script(session, db.list_edits(conn, session_id))` and passes `edited_slides={e.slide_n for e in edits}` (Task 5 adds that parameter to `build_feedback_request`; until then pass nothing — Task 5 wires it).

- [ ] **Step 1: Write the failing tests** (reuse the file's `service()` fixture style; `FIXTURE` script)

```python
def test_seed_once_then_the_file_is_ignored(tmp_path):
    path = tmp_path / "r.md"; path.write_text(FIXTURE.read_text("utf-8"), "utf-8")
    svc, conn = make(tmp_path, script_path=path)
    assert svc.load_script(conn).slides[0].title == "Capa"
    path.write_text("garbage", "utf-8")
    assert svc.load_script(conn).slides[0].title == "Capa"
    path.unlink()
    assert len(svc.load_script(conn).slides) == 4

def test_edit_persists_into_the_next_session(tmp_path):
    sid = svc.start(conn, 250)
    r = svc.edit_slide(conn, sid, 2, 1, 61_000, '"Começo agora."')
    assert (r.text, r.word_count) == ("Começo agora.", 2)
    assert svc.load_script(conn).slides[1].text == "Começo agora."
    sid2 = svc.start(conn, 250)
    assert script_from_json(rdb.get_session(conn, sid2).script_json).slides[1].text == "Começo agora."
    # The first session's snapshot is untouched: before == original.
    assert script_from_json(rdb.get_session(conn, sid).script_json).slides[1].text == "Começo."

def test_edit_rules(tmp_path):
    # not recording -> RehearsalConflict; slide 9 -> RehearsalConflict; "" -> InvalidText;
    # "## x" line -> InvalidText; same text -> RehearsalConflict("texto igual ao atual");
    # second edit of the same slide has before_text == first after_text

def test_session_final_script_applies_edits_in_order(): ...  # pure, two edits on one slide

def test_download_renders_current_texts(tmp_path):
    name, md = svc.download(conn)
    assert name == "r.md"
    assert parse_script(md) == svc.load_script(conn)

def test_feedback_request_uses_the_final_text(tmp_path):
    # start, edit slide 1, submit a segment for slide 1, finish -> fake.requests[0].slides[0].script_text is the edited text
```

- [ ] **Step 2: Run to verify they fail**

Run: `uv run pytest tests/test_rehearsal_service.py -q`

- [ ] **Step 3: Implement**

Resolve the path once in `__init__` (`script_path.resolve()` when set). Keep `submit_segment` and the analysis worker untouched.

- [ ] **Step 4: Run the suite**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy`
Expected: PASS. `tests/test_rehearsal_api.py` calls `load_script()` through the route: update the route call in the same commit if it breaks (`service.load_script(conn)` with the `RehearsalConn` dependency).

- [ ] **Step 5: Commit**

```bash
git add src/loquor/rehearsal/service.py src/loquor/rehearsal/routes.py tests/
git commit -m "rehearsal: seed the working script once, store slide edits, render the download"
```

---

### Task 4: Acoustic fluency numbers from nuclei

**Files:**
- Modify: `src/loquor/rehearsal/metrics.py`
- Test: `tests/test_rehearsal_metrics.py`

**Interfaces:**
- Produces: `SlidePart.nuclei_ms: list[int]` replaces `nuclei_count: int` (same position; `nuclei_count` is `len(nuclei_ms)` where needed). Update the test helper `part()` to pass `[i * 100 for i in range(10)]` so articulation tests keep their numbers.
- Produces: `nuclei_runs(nuclei_ms: list[int], pauses: list[Interval]) -> list[int]` (pure: sort the pauses; a nucleus belongs to the run after the last pause that ends at or before it, i.e. runs are split at each pause's `end_ms`; runs with zero nuclei are dropped; nuclei inside a pause (rare) go to the run before it).
- Produces on `SlideMetrics`: `speech_rate_nuclei_per_s: float | None` (nuclei / (window_ms/1000) when analysed and window > 0), `mean_run_nuclei: float | None` (sum of runs / number of runs when analysed and runs > 0), `runs: int`, `nuclei: int`. Runs are computed per part over `pauses(trimmed_part_intervals, threshold_ms)` and concatenated (a part boundary ends a run).
- Produces on `Totals`: `speech_rate_nuclei_per_s` (sum nuclei / sum window over analysed slides), `mean_run_nuclei` (sum nuclei / sum runs over analysed slides), `runs: int`.
- Update the module docstring: "the acoustic speed set (speech rate, articulation rate, mean length of run) is counted in syllable nuclei, never in ASR words or text syllables; it stays on the rehearsal's own axis".

- [ ] **Step 1: Write the failing tests**

```python
def test_nuclei_runs_split_at_pauses():
    assert nuclei_runs([100, 200, 900, 1000, 1100], [S(300, 800)]) == [2, 3]
    assert nuclei_runs([100, 200], [S(300, 800)]) == [2]          # empty trailing run dropped
    assert nuclei_runs([], [S(300, 800)]) == []
    assert nuclei_runs([100, 500, 900], [S(300, 800)]) == [2, 1]  # a nucleus inside a pause joins the run before

def test_speech_rate_and_mean_run_per_slide():
    nuclei = [100, 200, 900, 1000, 1100]
    p = SlidePart(2_000, [S(0, 50), P(50, 300), S(300, 800), P(800, 1_200), S(1_200, 2_000)], words(5), nuclei, True)
    m = slide_metrics(slide(), [p], 250)
    assert m.nuclei == 5 and m.runs == 2 and m.mean_run_nuclei == 2.5
    assert m.speech_rate_nuclei_per_s == pytest.approx(5 / 1.15)  # window 50..1200

def test_runs_do_not_span_parts(): ...  # two parts, each with one run and no pause -> runs == 2

def test_totals_pool_runs_and_nuclei_as_ratios_of_sums(): ...
def test_unanalysed_slide_has_null_fluency(): ...
```

- [ ] **Step 2: Run to verify they fail**; **Step 3: Implement**; **Step 4: Run** `uv run pytest -q && uv run ruff check . && uv run mypy` (`report.py` builds `SlidePart` with `len(nuclei)`: change it to pass the list); **Step 5: Commit**

```bash
git commit -am "rehearsal: speech rate and mean length of run in syllable nuclei"
```

---

### Task 5: Report fields for texts and edits; feedback marks edited slides

**Files:**
- Modify: `src/loquor/rehearsal/report.py`, `src/loquor/rehearsal/feedback.py`
- Test: `tests/test_rehearsal_report.py`, `tests/test_rehearsal_feedback.py`

**Interfaces:**
- Consumes: `session_final_script` (Task 3), `SlideEdit` (Task 2).
- Produces: `build_report(session, segments, intervals_of, threshold_ms, edits: list[SlideEdit] = [])` (keep a default so old callers work; the route passes `db.list_edits`). `SlideReport` gains `text_before: str`, `text_after: str`, `edited: bool`, `edits: list[EditRef]` with `@dataclass(frozen=True) class EditRef: id: int; part: int; elapsed_ms: int; created_at: str`. `RehearsalReport` gains `slides_edited: int`. Metrics are computed on the final script's slides (so `words_scripted` follows `text_after`); the feedback and the checkpoints are unchanged.
- Produces: `build_feedback_request(script, segments, edited_slides: set[int] = frozenset())`; `FeedbackSlide.edited: bool`; the request text (in `ClaudeFeedback`'s stdin builder) writes `ROTEIRO (roteiro editado durante esta tomada):` for edited slides and `ROTEIRO:` otherwise. Task 3's `request_feedback` passes `edited_slides`.

- [ ] **Step 1: Write the failing tests**

```python
def test_report_texts_before_and_after_with_edits():
    edits = [SlideEdit(1, 1, 1, 2, 1, 61_000, "c d", "c d e", "2026-11-09T10:01:01")]
    r = build_report(session(), [seg(...)], lambda _: [], 250, edits)
    s2 = r.slides[1]
    assert (s2.text_before, s2.text_after, s2.edited) == ("c d", "c d e", True)
    assert s2.metrics.words_scripted == 3
    assert s2.edits == [EditRef(1, 1, 61_000, "2026-11-09T10:01:01")]
    assert r.slides[0].edited is False and r.slides[0].text_before == r.slides[0].text_after
    assert r.slides_edited == 1

def test_report_without_edits_has_before_equal_after(): ...
def test_feedback_request_marks_edited_slides(): ...   # FeedbackSlide.edited and the stdin text contains "(roteiro editado durante esta tomada)"
```

- [ ] **Step 2: Run to verify they fail**; **Step 3: Implement**; **Step 4: Run** full backend checks; **Step 5: Commit**

```bash
git commit -am "rehearsal: before/final texts and edit log in the report, edited slides marked for feedback"
```

---

### Task 6: Routes: edits, download, current script; API acceptance tests

**Files:**
- Modify: `src/loquor/rehearsal/routes.py`
- Test: `tests/test_rehearsal_api.py`

**Interfaces:**
- Consumes: Tasks 3 and 5.
- Produces: `GET /api/rehearsal/script` → current working script (`service.load_script(conn)`).
- Produces: `POST /api/rehearsal/sessions/{id}/edits`, body `class EditBody(BaseModel): slide_n: int = Field(ge=1); part: int = Field(ge=1); elapsed_ms: int = Field(ge=0); text: str` → 201 `{"edit_id", "slide_n", "text", "word_count"}`; `InvalidText` → 422 with the message as `detail`; `RehearsalConflict` → 409; `RehearsalNotFound` → 404.
- Produces: `GET /api/rehearsal/script/download` → `PlainTextResponse(markdown, media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{filename}"'})`; 404 when unconfigured. Declare it before `GET /script`'s siblings so the path does not clash (it does not: different literal path).
- `GET /sessions/{id}/report` passes `db.list_edits(conn, session_id)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_edit_then_next_session_starts_from_it(tmp_path): ...  # POST edits 201; GET /script shows it; POST /sessions snapshot shows it; report of the first session: text_before != text_after, slides_edited == 1

def test_edit_validation(tmp_path): ...  # 422 blank, 422 "## " line (detail in Portuguese), 409 same text, 409 after finish, 404 unknown session

def test_download_is_markdown_that_parses_to_the_current_script(tmp_path): ...  # content-type, Content-Disposition filename "roteiro.md", parse_script(body) == GET /script

def test_seed_file_changes_are_ignored_after_the_seed(tmp_path): ...  # overwrite the .md, GET /script unchanged

def test_report_of_a_session_without_script_id(tmp_path): ...  # insert a session row with script_id NULL via the app's conn, GET report 200, slides_edited == 0
```

- [ ] **Step 2: Run to verify they fail**; **Step 3: Implement**; **Step 4: Run** full backend checks; **Step 5: Commit**

```bash
git commit -am "rehearsal: edit and download routes, script from the working copy"
```

---

### Task 7: Frontend: `editing` phase and a generic upload queue

**Files:**
- Modify: `frontend/src/rehearsalPhase.ts`, `frontend/src/uploadQueue.ts`
- Test: `frontend/src/rehearsalPhase.test.ts`, `frontend/src/uploadQueue.test.ts`

**Interfaces:**
- Produces: `RehearsalPhase` gains `"editing"`; events `{ type: "EDIT" }` (`paused` → `editing`, same slide/part) and `{ type: "EDIT_DONE" }` (`editing` → `paused`). `editing` returns the same state for every other event except `FAIL`/`RESET` (which behave as everywhere).
- Produces: `UploadQueue<T>` generic: `constructor(send: (item: T) => Promise<void>, opts)`, `push(item: T)`, `drain(): Promise<{ failed: T[] }>`; `UploadItem` stays exported as the segment shape; add `export interface EditItem { kind: "edit"; slide: number; part: number; elapsedMs: number; text: string }` and `export type SegmentItem = UploadItem & { kind: "segment" }`, `export type QueueItem = SegmentItem | EditItem`. Existing behaviour (order, retries, permanent failures, `onStatus`) unchanged.

- [ ] **Step 1: Write the failing tests**

```ts
it("pauses into editing and back", () => {
  const paused = transition(recording, { type: "PAUSE" });
  const editing = transition(paused, { type: "EDIT" });
  expect(editing).toMatchObject({ phase: "editing", slide: 1, part: 1 });
  expect(transition(editing, { type: "RESUME" })).toBe(editing);
  expect(transition(editing, { type: "FINISH" })).toBe(editing);
  expect(transition(editing, { type: "NEXT" })).toBe(editing);
  expect(transition(editing, { type: "EDIT_DONE" })).toMatchObject({ phase: "paused", part: 1 });
  expect(transition(recording, { type: "EDIT" })).toBe(recording);
});
```

```ts
it("carries edits in order with the parts", async () => {
  const sent: string[] = [];
  const queue = new UploadQueue<QueueItem>(async (i) => { sent.push(i.kind === "edit" ? `e${i.slide}.${i.part}` : `s${i.slide}.${i.part}`); }, { delayMs: 0 });
  queue.push({ kind: "segment", ...item(1) });
  queue.push({ kind: "edit", slide: 1, part: 1, elapsedMs: 10, text: "x" });
  queue.push({ kind: "segment", ...item(1, 2) });
  const { failed } = await queue.drain();
  expect(sent).toEqual(["s1.1", "e1.1", "s1.2"]);
  expect(failed).toEqual([]);
});
```

- [ ] **Step 2: Run to verify they fail** (`cd frontend && npm test`); **Step 3: Implement**; **Step 4: Run** `npm test && npm run build`; **Step 5: Commit**

```bash
git commit -am "frontend: editing phase for the rehearsal, generic upload queue"
```

---

### Task 8: Frontend: edit in place while paused

**Files:**
- Modify: `frontend/src/rehearsal.ts`, `frontend/src/rehearsalApi.ts`, `frontend/index.html`, `frontend/src/styles.css`
- Test: `frontend/src/rehearsalApi.test.ts` (the new wrapper's error mapping only; the view is covered by Task 10)

**Interfaces:**
- Consumes: Task 7 (`editing`, `QueueItem`), Task 6 (`POST …/edits`).
- Produces in `rehearsalApi.ts`: `saveEdit(sessionId, meta: { slide_n; part; elapsed_ms; text }) -> Promise<EditReceipt>` with `interface EditReceipt { edit_id: number; slide_n: number; text: string; word_count: number }`; `isRetryableUpload` already treats 409/422 as permanent. Also `export const DOWNLOAD_URL = "/api/rehearsal/script/download"`.
- Produces in `index.html`: `<button id="rehearsal-resume" type="button" hidden>Retomar</button>` next to "Encerrar"; the keys hint becomes `<kbd>Espaço</kbd> começar / pausar / retomar · <kbd>→</kbd> próximo slide · <kbd>Esc</kbd> sai da edição; duas vezes: encerrar`; under the setup summary a link `<a id="rehearsal-download" class="rehearsal-download" href="/api/rehearsal/script/download" download>Baixar roteiro atual (.md)</a>`.
- Produces in `rehearsal.ts`:
  - `pause()` → after cut/stopClock/PAUSE, call `openEditor()`: renders `<h2>` + `<textarea id="rehearsal-editor" class="rehearsal-editor" lang="pt-BR" spellcheck="false">` with the slide's current text, focuses it, moves the caret to the end, dispatches `EDIT`. Status: "Pausado · editando. Esc sai da edição."
  - A `keydown` listener on the textarea: `Escape` → `event.stopPropagation()` (the window handler must not see it), `event.preventDefault()`, `closeEditor()`. Everything else is typing. The window handler already ignores keys whose target is a textarea.
  - `closeEditor()`: `const text = textarea.value`; if `text.trim() === ""` → say "Texto vazio: edição não salva." and keep the previous text in the textarea; else if `text !== current` → `queue.push({ kind: "edit", slide, part, elapsedMs: Math.round(elapsedMs), text })` and `script.slides[slide-1].text = text` (local copy; the server normalises); then `textarea.blur()`, dispatch `EDIT_DONE`, status "Pausado. Espaço para retomar."
  - `focus` on the textarea while `paused` → dispatch `EDIT` (clicking back in).
  - `resume()` now: if `editing`, `closeEditor()` first; then as today, and `showSlide(state.slide)` so the rendered text replaces the textarea.
  - `finish()` from `editing` or `paused`: `closeEditor()` first (saves a pending change).
  - The queue's `send` branches on `item.kind`: segment → `uploadSegment` as today; edit → `saveEdit`. Failed edits count in the same status text; the finish flow's "trechos não foram enviados" message counts both kinds (word it "N envios falharam").
  - `rehearsal-resume` button: visible in `paused`/`editing`, calls `resume()` (`blurred`).
  - `pagehide`/`reset` unchanged (an unsent edit is lost with the take, as audio is).
- Produces in `styles.css`: `.rehearsal-editor` with the script pane's font, size and line-height, `width: 100%`, `min-height: 40vh`, `resize: vertical`, `background: #fffdf5`, `border: 1px dashed var(--green)`; `.rehearsal[data-phase="editing"] .rehearsal-deck-pane iframe` same dimming as paused and the "Pausado" badge shown for `editing` too (`.rehearsal[data-phase="editing"] .rehearsal-paused { display:flex }`); `.rehearsal-download` small muted link.

- [ ] **Step 1: Write the failing test** for `saveEdit` (mock `fetch`: 201 → receipt; 422 → `RehearsalError` with the detail; 409 "texto igual ao atual" → `RehearsalError`, and `isRetryableUpload(error) === false`).
- [ ] **Step 2: Run to verify it fails**; **Step 3: Implement** everything above; **Step 4: Run** `npm test && npm run build`; **Step 5: Commit**

```bash
git commit -am "frontend: edit the current slide's script while paused, resume button, download link"
```

---

### Task 9: Frontend report: three text columns, edit log, download, fluency columns

**Files:**
- Modify: `frontend/src/rehearsalReport.ts`, `frontend/src/rehearsalApi.ts` (types), `frontend/src/styles.css`
- Test: `frontend/src/rehearsalReport.test.ts`

**Interfaces:**
- Consumes: Task 5's JSON (`text_before`, `text_after`, `edited`, `edits`, `slides_edited`; metrics `speech_rate_nuclei_per_s`, `mean_run_nuclei`, `runs`, `nuclei`; totals likewise).
- Produces: types in `rehearsalApi.ts` mirror the JSON exactly.
- Produces in `rehearsalReport.ts`:
  - `totalsHtml`: two more metrics: `<div class="metric"><span>Núcleos/s</span><strong>${num(t.speech_rate_nuclei_per_s, 1)}</strong></div>` and `<div class="metric"><span>Corrida média</span><strong>${num(t.mean_run_nuclei, 1)} núcleos</strong></div>`; after the strip: `<p class="rehearsal-edits-summary">${slidesEditedText} · <a href="${DOWNLOAD_URL}" download>Baixar roteiro atual (.md)</a></p>` where `slidesEditedText` is "Nenhum slide editado nesta tomada" / "1 slide editado nesta tomada" / "N slides editados nesta tomada".
  - `slideRow`: columns gain `núcleos/s` and `corrida` after `ppm`; the collapsed "Transcrição" row is replaced by `textsRowHtml(s)`: `<tr class="texts"><td></td><td colspan="10"><div class="texts-grid"><div><h5>Antes do ensaio</h5>${paragraphs(s.text_before)}</div><div><h5>Roteiro final</h5>${s.edited ? paragraphs(s.text_after) : '<p class="muted">sem edição nesta tomada</p>'}</div><div><h5>O que você disse</h5>${s.transcript ? `<p class="spoken">${escapeHtml(s.transcript)}</p>` : `<p class="muted">${statusText(s) || "—"}</p>`}</div></div></td></tr>`, preceded (when `s.edited`) by `<p class="edited-note">Editado ${s.edits.length}× (${s.edits.map(e => `aos ${formatClock(e.elapsed_ms / 1000)}, parte ${e.part}`).join("; ")})</p>` inside the final column. `paragraphs(text)` splits on blank lines and escapes, as `showSlide` does.
  - The `<thead>` gains the two new column headers (`núcleos/s`, `corrida`).
- Produces in `styles.css`: `.rehearsal-report .texts-grid { display:grid; grid-template-columns: 1fr 1fr 1fr; gap: 12px; font-size: 0.9em }`, `h5` small green labels, `.spoken` monospace-ish muted, `.edited-note` small, stacks to one column under 900 px.

- [ ] **Step 1: Write the failing tests** (extend `slide()` fixture with the new fields; tests: three headings present per slide; unedited slide shows "sem edição nesta tomada"; edited slide shows both texts and "Editado 1× (aos 1:01, parte 1)"; totals contain "Núcleos/s", "Corrida média", the download link and "1 slide editado"; "Nenhum slide editado" when 0; statusText falls through to the spoken cell when there is no transcript; HTML is escaped in the texts).
- [ ] **Step 2: Run to verify they fail**; **Step 3: Implement**; **Step 4: Run** `npm test && npm run build`; **Step 5: Commit**

```bash
git commit -am "frontend: before/final/spoken per slide, edit log, fluency columns and download in the rehearsal report"
```

---

### Task 10: Browser test and docs

**Files:**
- Modify: `frontend/e2e/rehearsal.spec.ts`, `CLAUDE.md`

**Interfaces:**
- Consumes: Tasks 8 and 9. The mock must answer `POST /api/rehearsal/sessions/9/edits` (record the JSON body; reply 201 `{edit_id: n, slide_n, text, word_count}`; when the text contains a line starting with `## ` reply 422 `{detail: "o texto não pode ter linha começando com '## ' nem uma linha '---'"}`), and `GET /api/rehearsal/script/download` (200 text/markdown "# x"). The mocked `report` gains the new fields (slide 2 edited once at 61 000 ms, `slides_edited: 1`).

- [ ] **Step 1: Write the failing tests**

```ts
test("pause, edit the slide text, resume, finish: the edit is sent and the report shows it", async ({ page }) => {
  // start, → to S2, Space (paused -> editing: textarea focused with S2's text), type " Mais uma frase.",
  // Escape (phase paused; textarea still visible), Space (recording; the pane shows the new text, no textarea),
  // → , → finish. seen.edits == [{ slide_n: 2, part: 1, text: "Usei um método simples. Mais uma frase." }] with elapsed_ms >= 0;
  // the edit was sent after segment 2.1 (order of seen.calls). Report: ".texts-grid" count 3, "1 slide editado",
  // "Editado 1× (aos 1:01, parte 1)", download link href ends with /script/download.
});

test("a blank edit is not saved and the previous text stays", ...);       // Review Focus 1
test("a refused edit shows the server's message", ...);                   // Review Focus 2: type "\n## S9", Escape -> status contains "## "; finish still possible with "Encerrar sem os trechos"
test("pausing the same slide twice edits the latest text with part 2", ...); // Review Focus 4: two edits on S1, second textarea opens on the first edit's text, seen.edits[1].part == 2
test("Esc inside the textarea never counts toward finishing", ...);        // Escape (leave editor), Escape (arms), wait > 2 s, Escape (arms again): still recording/paused, no finish call
```

- [ ] **Step 2: Run to verify they fail** (`cd frontend && npm run test:ui`); **Step 3: Make them pass** (fix the view, not the tests, unless a test contradicts the spec); **Step 4: Full checks** `uv run pytest -q && uv run ruff check . && uv run mypy && cd frontend && npm test && npm run build && npm run test:ui`.
- [ ] **Step 5: CLAUDE.md**: in the rehearsal paragraph add one sentence: "The script is seeded once from `LOQUOR_REHEARSAL_SCRIPT` into `rehearsal.db` and edited there during pauses; the file is never re-read (delete the `rehearsal_scripts` row to reseed)." Add milestone line `- **R2** — Living script: edit while paused, persisted across takes, `.md` download, before/final/spoken report. *Done.*` Keep it short.
- [ ] **Step 6: Commit**

```bash
git add frontend/e2e/rehearsal.spec.ts CLAUDE.md
git commit -m "rehearsal: browser test for editing while paused; claude.md"
```
