# Rehearsal Script Review View Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `#rehearsal-script` page listing every slide of the living script with the deck slide beside an editable text, saving each slide on blur or Ctrl+Enter into the same edit log the pause editor uses.

**Architecture:** `rehearsal_slide_edits.session_id` becomes nullable (table rebuild migration); the service gains `edit_script_slide` sharing the pause editor's rules through one private helper; one `PUT /api/rehearsal/script/slides/{n}` route. The frontend gets a `rehearsalScriptView.ts` module (pure HTML builders and a pure save decision, unit-tested in node; DOM wiring tested in the browser), a shared `rehearsalDeck.ts` extracted from `rehearsal.ts`, and a new branch of `rehearsal.show`.

**Tech Stack:** Python 3.12 / FastAPI / SQLite / pytest; TypeScript / Vite / vitest (node environment, no jsdom) / Playwright UI config with all `/api` mocked.

**Spec:** `docs/superpowers/specs/2026-11-11-rehearsal-script-review-design.md`

## Global Constraints

- Audio and text never leave the machine from this view: only calls to the local `/api/rehearsal` routes.
- Frontend stays minimal: plain TypeScript, no framework, no new npm dependency. Portuguese copy lives in the rehearsal modules, never in `i18n.ts`.
- The `.md` on disk is never re-read; the living script is `rehearsal.db` only.
- Text rules are the server's `script.normalize_text`; refusal copy is exactly `o texto não pode ter linha começando com '## ' nem uma linha '---'` (422) and `O texto não pode ficar vazio.`; unchanged text is 409 `texto igual ao atual`; a recording take is 409 `Há um ensaio em andamento.`.
- Commit style: lowercase imperative subject, no trailers, no attribution lines.
- Every task ends green: `uv run pytest -q && uv run ruff check . && uv run mypy` for backend tasks; `cd frontend && npm test && npm run build` for frontend tasks (plus `npm run test:ui` in Task 5).

## Review Focus

1. An old `rehearsal.db` with edit rows and `session_id NOT NULL`: after upgrade every row, its index and its foreign keys are intact, and opening it twice is harmless (Task 1 tests).
2. A review edit saved while a take is recording in another tab: refused with 409 and the field keeps the text; the take is unaffected (Task 2 test; Task 5 browser test).
3. A slide number outside the script (0, 99) on the PUT route: 404, never a 500 (Task 2 test).
4. Clicking away from a field after Esc: no request is sent (Task 4 `decideSave` unchanged case; Task 5 browser test).
5. The deck not configured: rows render with a plain "S<n>" box and the page still saves (Task 4 `scriptRowHtml` test with `deck=false`).

---

### Task 1: Edits without a session (db)

**Files:**
- Modify: `src/loquor/rehearsal/db.py` (`SCHEMA` edits table, `SlideEdit`, `insert_edit`, `_migrate`)
- Test: `tests/test_rehearsal_db.py`

**Interfaces:**
- Produces: `SlideEdit.session_id: int | None`; `insert_edit(conn, *, script_id, session_id: int | None, slide_n, part, elapsed_ms, before_text, after_text) -> int`; `_migrate_edits_nullable_session(conn)`.
- `list_edits(conn, session_id)` and `latest_texts(conn, script_id)` unchanged.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_rehearsal_db.py`; `_edit` and `_two_sessions` helpers already exist there)

```python
def test_edit_without_a_session(conn: sqlite3.Connection) -> None:
    script_id = rdb.create_working_script(conn, "/a.md", "# t\n")
    s1, _ = _two_sessions(conn, script_id)
    _edit(conn, script_id, s1, 2, 1, "b")
    rid = rdb.insert_edit(
        conn, script_id=script_id, session_id=None, slide_n=2, part=0, elapsed_ms=0,
        before_text="b", after_text="c",
    )
    assert rid > 0
    assert rdb.latest_texts(conn, script_id) == {2: "c"}
    assert [e.after_text for e in rdb.list_edits(conn, s1)] == ["b"]  # review edits are nobody's


OLD_EDITS_DDL = """
CREATE TABLE rehearsal_scripts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_path TEXT NOT NULL UNIQUE,
    markdown TEXT NOT NULL,
    seeded_at TEXT NOT NULL
);
CREATE TABLE rehearsal_slide_edits (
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
CREATE INDEX idx_rehearsal_slide_edits_script ON rehearsal_slide_edits(script_id, slide_n, id);
"""


def test_old_edits_table_is_rebuilt_with_nullable_session(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.executescript(OLD_SESSIONS_DDL + OLD_EDITS_DDL)
    raw.execute("INSERT INTO rehearsal_scripts (source_path, markdown, seeded_at) VALUES ('/a.md', '# t', 'x')")
    raw.execute(
        "INSERT INTO rehearsal_sessions (started_at, pause_threshold_ms, script_json)"
        " VALUES ('2026-11-09T10:00:00', 250, '{}')"
    )
    raw.execute(
        "INSERT INTO rehearsal_slide_edits (script_id, session_id, slide_n, part, elapsed_ms,"
        " before_text, after_text, created_at) VALUES (1, 1, 2, 1, 5, 'a', 'b', 'x')"
    )
    raw.commit()
    raw.close()
    conn = rdb.connect(path)
    cols = {r[1]: r[3] for r in conn.execute("PRAGMA table_info(rehearsal_slide_edits)")}
    assert cols["session_id"] == 0  # notnull flag cleared
    [edit] = rdb.list_edits(conn, 1)
    assert (edit.id, edit.session_id, edit.after_text) == (1, 1, "b")
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    names = {r[1] for r in conn.execute("PRAGMA index_list(rehearsal_slide_edits)")}
    assert "idx_rehearsal_slide_edits_script" in names
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    conn.execute("DELETE FROM rehearsal_scripts")  # the cascade survived the rebuild
    assert conn.execute("SELECT COUNT(*) FROM rehearsal_slide_edits").fetchone()[0] == 0
    rdb.connect(path)  # idempotent
```

- [ ] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_rehearsal_db.py -q -k "without_a_session or rebuilt_with_nullable"`
Expected: FAIL (`NOT NULL constraint failed` / `notnull` is 1).

- [ ] **Step 3: Implement**

In `SCHEMA`, make `session_id INTEGER REFERENCES rehearsal_sessions(id) ON DELETE CASCADE` (drop `NOT NULL`). `SlideEdit.session_id: int | None`; `insert_edit(..., session_id: int | None, ...)`. Add `_migrate_edits_nullable_session(conn)` called from `_migrate` after `_migrate_scripts_autoincrement`: read `PRAGMA table_info(rehearsal_slide_edits)`; if `session_id` has `notnull == 1`, run inside `BEGIN IMMEDIATE` / `COMMIT` (rollback on error): `CREATE TABLE rehearsal_slide_edits_new (...)` with the new definition, `INSERT INTO rehearsal_slide_edits_new SELECT * FROM rehearsal_slide_edits`, `DROP TABLE rehearsal_slide_edits`, `ALTER TABLE rehearsal_slide_edits_new RENAME TO rehearsal_slide_edits`, `CREATE INDEX IF NOT EXISTS idx_rehearsal_slide_edits_script ...`. Foreign keys stay ON (nothing references the edits table). Keep the column list explicit in both CREATE statements by reusing one module-level `_EDITS_COLUMNS` string for the table body, used by `SCHEMA` too, so the two cannot drift.

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_rehearsal_db.py -q && uv run ruff check . && uv run mypy`
Expected: all pass, clean.

- [ ] **Step 5: Commit**

```bash
git add src/loquor/rehearsal/db.py tests/test_rehearsal_db.py
git commit -m "rehearsal: slide edits may belong to no session"
```

---

### Task 2: `edit_script_slide` service method and the PUT route

**Files:**
- Modify: `src/loquor/rehearsal/service.py` (`edit_slide` 182-220, new helper, new method, new constant)
- Modify: `src/loquor/rehearsal/routes.py` (new route near `edit_slide` at 97)
- Test: `tests/test_rehearsal_service.py`, `tests/test_rehearsal_api.py`

**Interfaces:**
- Consumes: Task 1 `insert_edit(session_id=None)`.
- Produces: `TAKE_IN_PROGRESS = "Há um ensaio em andamento."`; `RehearsalService.edit_script_slide(conn, slide_n: int, text: str) -> EditReceipt`; `db.any_session_recording(conn) -> bool`; route `PUT /api/rehearsal/script/slides/{slide_n}` body `{"text": str}` → 200 `{edit_id, slide_n, text, word_count}`; errors 422 / 409 / 404 (not found and script unavailable alike, as `_http` already maps them) via the existing `_http`.

- [ ] **Step 1: Write the failing service tests** (append to `tests/test_rehearsal_service.py`; `make` and `FIXTURE` exist; import `TAKE_IN_PROGRESS` from the service)

```python
def test_edit_script_slide_outside_a_take(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    r = svc.edit_script_slide(conn, 2, ' "Começo de novo." ')
    assert (r.slide_n, r.text, r.word_count) == (2, "Começo de novo.", 3)
    assert svc.load_script(conn).slides[1].text == "Começo de novo."
    script_id, _ = svc.working_copy(conn)
    [row] = conn.execute("SELECT * FROM rehearsal_slide_edits").fetchall()
    assert (row["session_id"], row["part"], row["elapsed_ms"]) == (None, 0, 0)
    assert (row["before_text"], row["after_text"]) == ("Começo.", "Começo de novo.")
    assert row["script_id"] == script_id
    # The next take snapshots the new text and its own report has no edits.
    sid = svc.start(conn, 250)
    s = rdb.get_session(conn, sid)
    assert s is not None
    assert script_from_json(s.script_json).slides[1].text == "Começo de novo."
    assert rdb.list_edits(conn, sid) == []
    # A second review edit builds on the first.
    r2 = svc.edit_script_slide(conn, 2, "Terceira versão.")
    assert r2.edit_id > r.edit_id
    rows = conn.execute("SELECT before_text FROM rehearsal_slide_edits ORDER BY id").fetchall()
    assert [x["before_text"] for x in rows] == ["Começo.", "Começo de novo."]


def test_edit_script_slide_rules(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    with pytest.raises(RehearsalNotFound):
        svc.edit_script_slide(conn, 9, "Texto.")
    with pytest.raises(RehearsalNotFound):
        svc.edit_script_slide(conn, 0, "Texto.")
    with pytest.raises(InvalidText, match="vazio"):
        svc.edit_script_slide(conn, 2, '""')
    with pytest.raises(InvalidText, match="## "):
        svc.edit_script_slide(conn, 2, "Texto.\n## x")
    with pytest.raises(RehearsalConflict, match="texto igual ao atual"):
        svc.edit_script_slide(conn, 2, "Começo.")
    assert conn.execute("SELECT COUNT(*) FROM rehearsal_slide_edits").fetchone()[0] == 0


def test_edit_script_slide_refused_while_a_take_records(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path)
    sid = svc.start(conn, 250)
    with pytest.raises(RehearsalConflict, match=TAKE_IN_PROGRESS):
        svc.edit_script_slide(conn, 2, "Durante.")
    svc.finish(conn, sid)
    svc.edit_script_slide(conn, 2, "Depois.")
    sid2 = svc.start(conn, 250)
    svc.abandon(conn, sid2)
    svc.edit_script_slide(conn, 2, "Depois do abandono.")
    assert svc.load_script(conn).slides[1].text == "Depois do abandono."


def test_edit_script_slide_without_a_script_is_unavailable(tmp_path: Path) -> None:
    svc, conn, _ = make(tmp_path, use_default_script=False)
    with pytest.raises(ScriptUnavailable):
        svc.edit_script_slide(conn, 2, "Texto.")
```

- [ ] **Step 2: Write the failing route tests** (append to `tests/test_rehearsal_api.py`)

```python
def put_slide(client: TestClient, slide_n: int, text: str) -> Any:
    return client.put(f"/api/rehearsal/script/slides/{slide_n}", json={"text": text})


def test_put_script_slide_edits_the_living_script(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        resp = put_slide(client, 2, "Texto novo aqui.")
        assert resp.status_code == 200
        assert resp.json()["text"] == "Texto novo aqui."
        assert resp.json()["word_count"] == 3
        assert resp.json()["slide_n"] == 2
        assert "edit_id" in resp.json()
        assert client.get("/api/rehearsal/script").json()["slides"][1]["text"] == "Texto novo aqui."
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        report = client.get(f"/api/rehearsal/sessions/{sid}/report").json()
    assert report["slides_edited"] == 0
    assert report["slides"][1]["text_before"] == "Texto novo aqui."


def test_put_script_slide_errors(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        assert put_slide(client, 2, "   ").status_code == 422
        bad = put_slide(client, 2, "linha\n## título")
        assert bad.status_code == 422
        assert "o texto não pode ter linha começando com '## '" in bad.json()["detail"]
        same = put_slide(client, 2, "Começo.")
        assert same.status_code == 409
        assert same.json()["detail"] == "texto igual ao atual"
        assert put_slide(client, 99, "Outro.").status_code == 404
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        busy = put_slide(client, 2, "Durante.")
        assert busy.status_code == 409
        assert busy.json()["detail"] == "Há um ensaio em andamento."
        client.post(f"/api/rehearsal/sessions/{sid}/finish")
        assert put_slide(client, 2, "Depois.").status_code == 200
    with make_client(tmp_path / "noscript", script=False) as client:
        assert put_slide(client, 2, "Texto.").status_code == 404
```

- [ ] **Step 3: Run them to verify they fail**

Run: `uv run pytest tests/test_rehearsal_service.py tests/test_rehearsal_api.py -q -k "script_slide"`
Expected: FAIL with `AttributeError: edit_script_slide` / 404 or 405 from the route.

- [ ] **Step 4: Implement**

`db.any_session_recording(conn) -> bool` (`SELECT 1 FROM rehearsal_sessions WHERE status = 'recording' LIMIT 1`). In `service.py`: `TAKE_IN_PROGRESS = "Há um ensaio em andamento."`; a private `_record_edit(self, conn, *, script_id: int, session_id: int | None, slide_n: int, part: int, elapsed_ms: int, current_text: str, text: str) -> EditReceipt` holding normalisation (`InvalidText` on `ScriptError`), the empty check, the same-text 409 and the insert plus receipt; `edit_slide` keeps its session checks and calls it; `edit_script_slide(self, conn, slide_n, text)`: `if db.any_session_recording(conn): raise RehearsalConflict(TAKE_IN_PROGRESS)`; `script_id, script = self.working_copy(conn)`; slide lookup → `RehearsalNotFound(f"Slide {slide_n} fora do roteiro.")`; `_record_edit(..., session_id=None, part=0, elapsed_ms=0, current_text=slide.text, text=text)`. Route: `class SlideText(BaseModel): text: str`; `@router.put("/script/slides/{slide_n}")` returning `asdict`-style dict as the edits route does, errors through `_http`.

- [ ] **Step 5: Run the backend suite**

Run: `uv run pytest -q && uv run ruff check . && uv run mypy`
Expected: all pass, clean.

- [ ] **Step 6: Commit**

```bash
git add src/loquor/rehearsal/service.py src/loquor/rehearsal/db.py src/loquor/rehearsal/routes.py tests/test_rehearsal_service.py tests/test_rehearsal_api.py
git commit -m "rehearsal: edit a slide of the living script outside a take"
```

---

### Task 3: Shared deck driver and the API wrapper

**Files:**
- Create: `frontend/src/rehearsalDeck.ts`
- Modify: `frontend/src/rehearsal.ts` (`DECK_URL` at 39, `driveDeck`/`setupDeck`/`load` listener at 211-240)
- Modify: `frontend/src/rehearsalApi.ts` (after `saveEdit` at 265)
- Test: `frontend/src/rehearsalApi.test.ts`

**Interfaces:**
- Produces: `rehearsalDeck.ts`: `export const DECK_URL = "/rehearsal-deck/index.html?hash=false"`; `export async function deckAvailable(): Promise<boolean>` (HEAD request, false on any error); `export function showDeckSlide(iframe: HTMLIFrameElement, n: number): void` (the `postMessage` with `{method: "slide", args: [n - 1, 0]}`, no-op without `contentWindow`).
- Produces: `rehearsalApi.ts`: `export const SAME_TEXT = "texto igual ao atual"`; `export function isSameText(status: number, detail: string | undefined): boolean` (409 and the detail); `export async function saveScriptSlide(slide_n: number, text: string): Promise<EditReceipt>` (PUT `${BASE}/script/slides/${slide_n}` with JSON `{text}`, through `parse`).

- [ ] **Step 1: Write the failing unit tests** (append to `frontend/src/rehearsalApi.test.ts`, following its existing style)

```ts
describe("isSameText", () => {
  it("is the 409 for an unchanged text and nothing else", () => {
    expect(isSameText(409, "texto igual ao atual")).toBe(true);
    expect(isSameText(409, "Há um ensaio em andamento.")).toBe(false);
    expect(isSameText(422, "texto igual ao atual")).toBe(false);
  });
});

describe("saveScriptSlide", () => {
  it("PUTs the text to the slide's route", async () => {
    const calls: { url: string; init: RequestInit }[] = [];
    globalThis.fetch = (async (url: string, init: RequestInit) => {
      calls.push({ url, init });
      return new Response(JSON.stringify({ edit_id: 3, slide_n: 2, text: "Novo.", word_count: 1 }), { status: 200 });
    }) as unknown as typeof fetch;
    const receipt = await saveScriptSlide(2, "Novo.");
    expect(receipt.edit_id).toBe(3);
    expect(calls[0].url).toBe("/api/rehearsal/script/slides/2");
    expect(calls[0].init.method).toBe("PUT");
    expect(JSON.parse(calls[0].init.body as string)).toEqual({ text: "Novo." });
  });
});
```

(Restore `globalThis.fetch` in an `afterEach` if the file does not already.)

- [ ] **Step 2: Run to verify they fail**

Run: `cd frontend && npx vitest run src/rehearsalApi.test.ts`
Expected: FAIL, `isSameText`/`saveScriptSlide` not exported.

- [ ] **Step 3: Implement** the three `rehearsalApi.ts` exports and `rehearsalDeck.ts`; in `rehearsal.ts` delete the local `DECK_URL`, import `DECK_URL`, `deckAvailable`, `showDeckSlide`, and make `driveDeck` call `showDeckSlide(deck, n)` and `setupDeck` call `deckAvailable()` (rename the local boolean to `hasDeck` to avoid shadowing the import). Behaviour of the take is unchanged.

- [ ] **Step 4: Verify**

Run: `cd frontend && npm test && npm run build && npx playwright test --config playwright.ui.config.ts rehearsal.spec.ts`
Expected: unit tests pass, build clean, the existing rehearsal browser tests still pass (the deck tests prove the extraction).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/rehearsalDeck.ts frontend/src/rehearsal.ts frontend/src/rehearsalApi.ts frontend/src/rehearsalApi.test.ts
git commit -m "frontend: share the deck driver and add the script slide save call"
```

---

### Task 4: `rehearsalScriptView.ts` pure parts

**Files:**
- Create: `frontend/src/rehearsalScriptView.ts`
- Test: `frontend/src/rehearsalScriptView.test.ts` (node environment: no DOM in these tests)

**Interfaces:**
- Consumes: `Script`, `ScriptSlide`, `EditReceipt`, `BLOCK_BREAKING_LINE`, `blockBreakingLine`, `normalizeScriptText` from `rehearsalApi.ts`; `formatClock` from `rehearsalReport.ts`; `escapeHtml` from `ui.ts`.
- Produces:
  - `export const EMPTY_TEXT = "O texto não pode ficar vazio."`
  - `export type SaveDecision = { kind: "unchanged" } | { kind: "refused"; message: string } | { kind: "save"; text: string }`
  - `export function decideSave(value: string, savedText: string): SaveDecision` — normalises `value`; equal to `savedText` → unchanged; `blockBreakingLine(value)` → refused `BLOCK_BREAKING_LINE`; empty → refused `EMPTY_TEXT`; else save with the normalised text. (Check order: unchanged first, so a saved text is never re-refused.)
  - `export function wordCount(text: string): number` — whitespace tokens of the normalised text, 0 when empty.
  - `export function savedAt(date: Date): string` — `✓ salvo HH:MM` (zero-padded local hours/minutes).
  - `export function headerHtml(script: Script): string` — `<p class="script-review-summary">` with `<title> · N slides · m:ss` and the download link `<a href="${DOWNLOAD_URL}" download>Baixar roteiro atual (.md)</a>`.
  - `export function scriptRowHtml(slide: ScriptSlide, deck: boolean): string` — `<section class="script-row" data-slide="n">` with `<div class="script-thumb">` (`<iframe tabindex="-1" title="Slide n" data-slide="n"></iframe>` with **no `src`** when `deck`, else `<div class="script-thumb-none">S<n></div>`), then `<div class="script-edit"><h3>S<n> — <title></h3><small>⏱ m:ss · <span class="script-words">K</span> palavras</small> <span class="script-saved" role="status"></span><textarea class="script-text" data-slide="n" rows="R">text</textarea></div>` where `R = max(4, count of lines + 1)`. Title and text go through `escapeHtml`.
  - `export function renderScriptReview(container, script, deck, actions): { dispose(): void }` — **declared here with a body that only sets `container.innerHTML` from `headerHtml` + rows and returns a no-op `dispose`**; Task 5 fills in the wiring.

- [ ] **Step 1: Write the failing tests**

```ts
import { describe, expect, it } from "vitest";
import { BLOCK_BREAKING_LINE } from "./rehearsalApi";
import { EMPTY_TEXT, decideSave, headerHtml, savedAt, scriptRowHtml, wordCount } from "./rehearsalScriptView";

const slide = { n: 2, title: "Divisor <b>", target_s: 65, text: "Começo.\n\nSegunda linha.", word_count: 3 };
const script = { title: "Ensaio", slides: [slide], checkpoints: [], total_target_s: 125 };

describe("decideSave", () => {
  it("unchanged after normalisation sends nothing", () => {
    expect(decideSave('  "Começo."\n', "Começo.")).toEqual({ kind: "unchanged" });
  });
  it("refuses a block-breaking line and an empty text, keeps the typed value", () => {
    expect(decideSave("Texto.\n## x", "Começo.")).toEqual({ kind: "refused", message: BLOCK_BREAKING_LINE });
    expect(decideSave("Texto.\n---", "Começo.")).toEqual({ kind: "refused", message: BLOCK_BREAKING_LINE });
    expect(decideSave('  ""  ', "Começo.")).toEqual({ kind: "refused", message: EMPTY_TEXT });
  });
  it("saves the normalised text", () => {
    expect(decideSave(' "Novo.\n\n\n\nFim." ', "Começo.")).toEqual({ kind: "save", text: "Novo.\n\nFim." });
  });
});

describe("wordCount and savedAt", () => {
  it("counts whitespace tokens of the normalised text", () => {
    expect(wordCount("  a  b\n\nc ")).toBe(3);
    expect(wordCount("   ")).toBe(0);
  });
  it("formats the local time", () => {
    expect(savedAt(new Date(2026, 10, 11, 9, 5))).toBe("✓ salvo 09:05");
  });
});

describe("html", () => {
  it("header has the title, count, total and download link", () => {
    const html = headerHtml(script);
    expect(html).toContain("Ensaio · 1 slides · 2:05");
    expect(html).toContain('href="/api/rehearsal/script/download" download');
  });
  it("a row has an src-less iframe with the deck and a plain box without", () => {
    const withDeck = scriptRowHtml(slide, true);
    expect(withDeck).toContain('<section class="script-row" data-slide="2">');
    expect(withDeck).toMatch(/<iframe[^>]*data-slide="2"[^>]*>/);
    expect(withDeck).not.toContain("src=");
    expect(withDeck).toContain("S2 — Divisor &lt;b&gt;");
    expect(withDeck).toContain("⏱ 1:05");
    expect(withDeck).toContain('<span class="script-words">3</span> palavras');
    expect(withDeck).toContain('<textarea class="script-text" data-slide="2" rows="4">Começo.\n\nSegunda linha.</textarea>');
    const noDeck = scriptRowHtml(slide, false);
    expect(noDeck).not.toContain("<iframe");
    expect(noDeck).toContain('<div class="script-thumb-none">S2</div>');
  });
});
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd frontend && npx vitest run src/rehearsalScriptView.test.ts`
Expected: FAIL, module not found.

- [ ] **Step 3: Implement** the module per the Interfaces block. `renderScriptReview` only assembles HTML in this task.

- [ ] **Step 4: Verify**

Run: `cd frontend && npm test && npm run build`
Expected: pass, clean.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/rehearsalScriptView.ts frontend/src/rehearsalScriptView.test.ts
git commit -m "frontend: script review view, pure parts"
```

---

### Task 5: The review page: wiring, route, styles, browser test, docs

**Files:**
- Modify: `frontend/src/rehearsalScriptView.ts` (`renderScriptReview` body)
- Modify: `frontend/src/rehearsal.ts` (`RehearsalViewHandle.show`, `show`/`hide` at 783-826, new elements)
- Modify: `frontend/src/main.ts` (`handleLocation` 349-371)
- Modify: `frontend/index.html` (352-381: link in `#rehearsal-setup`, new `<div id="rehearsal-script-review" class="rehearsal-script-review" hidden></div>` before `#rehearsal-status`)
- Modify: `frontend/src/styles.css` (append under `.rehearsal-script-review`)
- Modify: `frontend/e2e/rehearsal.spec.ts` (mock: `PUT /api/rehearsal/script/slides/N`; new tests)
- Modify: `CLAUDE.md` (living-script sentence; milestone R3)

**Interfaces:**
- Consumes: Task 3 `deckAvailable`, `showDeckSlide`, `saveScriptSlide`, `isSameText`, `RehearsalError`; Task 4 pure functions.
- Produces: `renderScriptReview(container: HTMLElement, script: Script, deck: boolean, actions: { save(slide_n: number, text: string): Promise<EditReceipt> }): { dispose(): void }`; `RehearsalViewHandle.show(target?: number | "script")`.

Behaviour of `renderScriptReview` (the spec's rules, exact copy):
- Each `textarea.script-text` keeps `savedText` (starts at the slide's text) in a closure/map.
- `input`: `.script-words` ← `wordCount(value)`; `.script-saved` cleared (text "" and class reset).
- `blur`, and `keydown` of Enter with `ctrlKey || metaKey`: `decideSave(value, savedText)`: unchanged → nothing; refused → `.script-saved` text = message, class `script-saved error`; save → textarea `disabled = true`, `await actions.save(n, text)`; on success `savedText = receipt.text`, textarea value = receipt.text, words = receipt.word_count, status = `savedAt(new Date())` class `script-saved ok`; on `RehearsalError` where `isSameText(status, message)` treat as success with the decided text; on any other error status = error message, class `script-saved error`, value kept; finally `disabled = false`.
- `keydown` Escape: value ← `savedText`, status cleared, words recomputed; `stopPropagation()` (the window Esc handler of the take must not see it, though it is inert outside a take). Keys are ignored while disabled (the browser does that).
- Thumbs: one `IntersectionObserver` with `rootMargin: "400px"`; when a row intersects, its iframe gets `src = DECK_URL` once; on the iframe's `load`, `showDeckSlide(iframe, n)`. `dispose()` disconnects the observer. If `IntersectionObserver` is undefined, set every `src` immediately.
- `rehearsal.show("script")`: if a take is in progress (`isBusy()`), return (never interrupt a take). Else `viewingReport = false`, `stopPolling()`, `reportRun += 1`, release the mic, hide setup/take/controls/report, show `#rehearsal-script-review`, set `progressEl` text to "" and hide the clock, then `getScript()` + `deckAvailable()`, and `renderScriptReview(container, script, deck, { save: saveScriptSlide })`, keeping the returned handle; `getScript` failure → `say(…)` exactly as `load()` does. `hide()` and a `show()` of another target call `dispose()`, clear the container and hide it. Add a `let review: { dispose(): void } | null` and `let viewingScript = false`; `render()` hides setup/take/controls/progress/clock when `viewingScript`.
- `main.ts`: `toRehearsal` also true for `#rehearsal-script`; `if (hash === "#rehearsal-script") { hide the three ids; game.hide(); rehearsal.show("script"); return; }` placed with the rehearsal branch.
- `index.html`: in `#rehearsal-setup`, after the download link: `<a id="rehearsal-review" class="rehearsal-download" href="#rehearsal-script">Revisar roteiro</a>` (`rehearsal.ts` appends `el("rehearsal-review")` next to the download link in its `setupEl.append(...)` line).
- Styles: `.rehearsal-script-review .script-row { display: grid; grid-template-columns: 220px 1fr; gap: 1rem; padding: 1rem 0; border-bottom: 1px solid var(--border, #ddd); }`, `.script-thumb { aspect-ratio: 16/9; background: #111; }`, `.script-thumb iframe { width: 100%; height: 100%; border: 0; pointer-events: none; }`, `.script-thumb-none` centred label, `.script-text { width: 100%; font: inherit from .rehearsal-script; resize: vertical; }`, `.script-saved.ok` green, `.script-saved.error` red, `@media (max-width: 1020px) { .script-row { grid-template-columns: 1fr; } }`.

- [ ] **Step 1: Extend the browser mock and write the failing browser tests** (in `frontend/e2e/rehearsal.spec.ts`; add `slideEdits: { slide_n: number; text: string }[]` to `Mock` and this branch to `mock()`):

```ts
    const put = key.match(/^PUT \/api\/rehearsal\/script\/slides\/(\d+)$/);
    if (put) {
      const slide_n = Number(put[1]);
      const body = request.postDataJSON() as { text: string };
      if (busyTake) return json({ detail: "Há um ensaio em andamento." }, 409);
      if (/^## /m.test(body.text))
        return json({ detail: "o texto não pode ter linha começando com '## ' nem uma linha '---'" }, 422);
      if (body.text === script.slides[slide_n - 1].text) return json({ detail: "texto igual ao atual" }, 409);
      seen.slideEdits.push({ slide_n, text: body.text });
      const words = body.text.split(/\s+/).filter(Boolean).length;
      return json({ edit_id: 100 + seen.slideEdits.length, slide_n, text: body.text, word_count: words });
    }
```

with `let busyTake = false` at module level (reset in a `test.beforeEach`). Tests:

```ts
test("review page: every slide with its text, blur saves, Ctrl+Enter saves, Esc restores", async ({ page }) => {
  const seen = await mock(page);
  await page.goto("/#rehearsal-script");
  const rows = page.locator(".script-row");
  await expect(rows).toHaveCount(3);
  await expect(page.locator(".script-review-summary")).toContainText("3 slides · 1:15");
  const frames = page.locator(".script-thumb iframe");
  await expect(frames.first()).toHaveAttribute("src", /rehearsal-deck/); // lazily loaded, first row visible
  const field = rows.nth(1).locator("textarea.script-text");
  await field.fill("Usei um método simples. E rápido.");
  await expect(rows.nth(1).locator(".script-words")).toHaveText("6");
  await field.blur();
  await expect(rows.nth(1).locator(".script-saved")).toHaveText(/✓ salvo \d\d:\d\d/);
  expect(seen.slideEdits).toEqual([{ slide_n: 2, text: "Usei um método simples. E rápido." }]);
  // Ctrl+Enter saves without leaving the field.
  await field.fill("Terceira versão.");
  await field.press("Control+Enter");
  await expect(rows.nth(1).locator(".script-saved")).toHaveText(/✓ salvo/);
  expect(seen.slideEdits.at(-1)).toEqual({ slide_n: 2, text: "Terceira versão." });
  // Esc restores the saved text; the blur that follows sends nothing.
  await field.fill("Rascunho descartado");
  await field.press("Escape");
  await expect(field).toHaveValue("Terceira versão.");
  await field.blur();
  expect(seen.slideEdits).toHaveLength(2);
  // Unchanged text after a reload: nothing is sent.
  await rows.nth(0).locator("textarea").fill(`  ${script.slides[0].text}  `);
  await rows.nth(0).locator("textarea").blur();
  expect(seen.calls.filter((c) => c.startsWith("PUT")).length).toBe(2);
});

test("review page: refusals keep the text and show why", async ({ page }) => {
  const seen = await mock(page);
  await page.goto("/#rehearsal-script");
  const row = page.locator(".script-row").nth(2);
  const field = row.locator("textarea.script-text");
  await field.fill("Obrigado.\n## Nova seção");
  await field.blur();
  await expect(row.locator(".script-saved")).toHaveText(/começando com '## '/);
  await expect(field).toHaveValue("Obrigado.\n## Nova seção");
  expect(seen.slideEdits).toEqual([]);
  await field.fill("   ");
  await field.blur();
  await expect(row.locator(".script-saved")).toHaveText("O texto não pode ficar vazio.");
  busyTake = true;
  await field.fill("Texto válido.");
  await field.blur();
  await expect(row.locator(".script-saved")).toHaveText("Há um ensaio em andamento.");
  await expect(field).toHaveValue("Texto válido.");
  busyTake = false;
  await field.press("Control+Enter");
  await expect(row.locator(".script-saved")).toHaveText(/✓ salvo/);
});

test("review page: the setup link leads there and the take is untouched", async ({ page }) => {
  await mock(page);
  await openReady(page);
  await page.locator("#rehearsal-review").click();
  await expect(page).toHaveURL(/#rehearsal-script$/);
  await expect(page.locator("#rehearsal-script-review")).toBeVisible();
  await expect(page.locator("#rehearsal-setup")).toBeHidden();
  await page.goBack();
  await expect(page.locator("#rehearsal-start")).toBeEnabled();
});
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd frontend && npx playwright test --config playwright.ui.config.ts rehearsal.spec.ts -g "review page"`
Expected: FAIL (no rows rendered).

- [ ] **Step 3: Implement** per the behaviour list above, in this order: `index.html`, `main.ts`, `rehearsal.ts`, `renderScriptReview`, `styles.css`.

- [ ] **Step 4: Verify everything**

Run: `cd frontend && npm test && npm run build && npm run test:ui`
Expected: all pass (existing take tests unchanged).

- [ ] **Step 5: Docs.** In `CLAUDE.md`, change the sentence "The script is seeded once … edited there during pauses;" to "… edited there during pauses or in the review view (`#rehearsal-script`);" and add the milestone line `- **R3** — Script review view: every slide with the deck beside an editable text, saved on blur, no session. *Done.*` after R2.

- [ ] **Step 6: Commit**

```bash
git add frontend/index.html frontend/src/main.ts frontend/src/rehearsal.ts frontend/src/rehearsalScriptView.ts frontend/src/styles.css frontend/e2e/rehearsal.spec.ts CLAUDE.md
git commit -m "rehearsal: review view of the whole script with the deck beside each slide"
```
