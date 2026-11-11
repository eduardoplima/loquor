# Rehearsal: whole-script review view — design

Date: 2026-11-11. Builds on `2026-11-09-rehearsal-design.md` (R1) and
`2026-11-10-rehearsal-script-edits-design.md` (R2).

## Intent

The owner rehearses a dissertation defense (25/11/2026) against a living script kept in
`rehearsal.db` (R2). Until now the script could only be changed during a pause of a take, one
slide at a time, under the clock. Between takes the owner wants to sit down with the whole talk
and rewrite it calmly: every slide of the deck in view, its text editable beside it, the way a
paused take looks, but for all 35 slides at once and with no session running.

Editing during pauses stays exactly as it is. This view is a second way of writing into the
same living script.

## Goals

- A page listing every slide of the working script, each with the deck slide on the left and
  the slide's current text editable on the right, with its title, ⏱ target (read-only) and the
  current word count.
- Saving without ceremony: leaving a changed field (blur) or Ctrl+Enter saves that slide. A
  discreet "✓ salvo HH:MM" confirms it. Esc restores the saved text of the field.
- Every save is an edit in the same `rehearsal_slide_edits` log, so the next take starts
  from the new text, the download reflects it, and a take's report keeps showing "antes do
  ensaio" as the text at the moment that take started.
- The same text rules as pause edits (`script.normalize_text`): no line starting with `## `,
  no `---` line, not empty, unchanged text is not an edit.

## Non-goals

- Reordering slides, changing titles or ⏱ targets, editing the `.md` on disk, undo beyond Esc
  before save, concurrent-edit detection across tabs, showing the per-slide edit history.

## Anti-goals

- Anything that re-reads `LOQUOR_REHEARSAL_SCRIPT` from disk (R2 rule: seeded once).
- A second store or a second edit log. One log, one `latest_texts`.

## Constraints

- Audio never leaves the machine; this view sends no text anywhere but the local server.
- Frontend stays minimal: plain TypeScript, no framework, Portuguese copy in the rehearsal
  modules, never in `i18n.ts`.
- Owner's commit style: lowercase imperative subject, no trailers.

## Design

### Storage: edits without a session

`rehearsal_slide_edits.session_id` becomes nullable. An edit made in the review view has
`session_id NULL`, `part 0`, `elapsed_ms 0`. SQLite cannot drop NOT NULL in place, so
`db._migrate` gains `_migrate_edits_nullable_session`: when `PRAGMA table_info` reports
`notnull = 1` for `session_id`, rebuild the table (create `rehearsal_slide_edits_new` with the
new definition, copy all rows, drop the old, rename, recreate the index). No table references
`rehearsal_slide_edits`, so dropping it with `PRAGMA foreign_keys = ON` (as `open_connection`
sets it) cascades nothing; the rebuild runs in one `BEGIN IMMEDIATE` block like the existing
`_migrate_scripts_autoincrement`. The `SCHEMA` constant is updated to the nullable form so
fresh databases need no migration. `SlideEdit.session_id` becomes `int | None`; `insert_edit`
takes `session_id: int | None`. The only readers of edit rows are `list_edits` (by session id,
so a NULL row never reaches `report.py`) and `latest_texts` (ignores the session); the builder
re-checks with `grep -n session_id src/loquor/rehearsal/*.py` before relying on that.

`latest_texts` is unchanged (it never looked at the session). `list_edits(conn, session_id)`
is unchanged: a session's log is still only its own edits, so the report of a take sees nothing
from the review view; those edits are already inside the take's `script_json` snapshot when the
take starts after them, which is exactly "antes do ensaio".

The reseed note in CLAUDE.md still holds: deleting the `rehearsal_scripts` row cascades every
edit, including review-view ones.

### Service

`RehearsalService.edit_script_slide(conn, slide_n, text) -> EditReceipt` (same receipt type as
`edit_slide`): refuses with `RehearsalConflict(TAKE_IN_PROGRESS)` ("Há um ensaio em andamento.")
while any session has status `recording` (my call: a take's `before_text` is computed from its
own snapshot and edits, so a review edit landing mid-take would be invisible to that take's
report yet win `latest_texts` by id; refusing keeps the two paths from interleaving, and the
view says so instead of saving); then resolves `working_copy(conn)`, finds the slide (404
`RehearsalNotFound` if `slide_n` is not in the script), normalises (`InvalidText` on `ScriptError` or empty), refuses
the unchanged text with `RehearsalConflict(SAME_TEXT)`, inserts the edit with
`session_id=None, part=0, elapsed_ms=0, before_text=<current text>`. The common body of
`edit_slide` and `edit_script_slide` (normalise, empty check, same-text check, insert, receipt)
moves into one private helper so the rules cannot drift.

### Route

`PUT /api/rehearsal/script/slides/{slide_n}` with body `{text: str}` → 200
`{edit_id, slide_n, text, word_count}`. Errors map as the pause-edit route does: 422
`InvalidText`, 409 `RehearsalConflict`, 404 `RehearsalNotFound` and `ScriptUnavailable` (as `_http` already maps it).
PUT because the client states the slide's new text; the server records the delta.

`GET /api/rehearsal/script` is unchanged and is what the view loads: `Script` with the
current text of every slide. The view needs no new read route.

### Frontend

- Route `#rehearsal-script`. `main.ts:handleLocation` treats it like `#rehearsal`
  (counts as `toRehearsal`, hides the other views, calls `rehearsal.show("script")`).
  `RehearsalViewHandle.show` takes `reportId?: number | "script"`; the existing calls are
  unchanged. Leaving the view needs no confirmation (nothing is in flight that matters: a
  blur save fires before navigation; an in-flight save completes on the server anyway).
- Entry point: a link "Revisar roteiro" in `#rehearsal-setup`, next to the download link.
- New module `frontend/src/rehearsalScriptView.ts`, `renderScriptReview(container, script,
  deckAvailable, actions: { save(slide_n, text): Promise<EditReceipt> })`. It owns the markup:
  a header (`script.title`, `N slides`, `script.total_target_s` as `m:ss`, the download link `DOWNLOAD_URL`),
  then one `<section class="script-row" data-slide="n">` per slide:
  - left: `<div class="script-thumb">` holding an `<iframe tabindex="-1" title="Slide n">`
    whose `src` is set only when the row enters the viewport (`IntersectionObserver`,
    `rootMargin: "400px"`); on `load` the frame is driven to slide `n-1` with the same
    `postMessage` call `rehearsal.ts` uses (`{method: "slide", args: [n-1, 0]}`). `pointer-events:
    none` on the iframe, as in the take. When the deck is not configured (`deckAvailable`
    false), the thumb shows "S<n>" on a plain box and no iframe is created.
  - right: `<h3>S<n> — <title></h3>`, `<small>⏱ m:ss · <k> palavras</small>`, a
    `<span class="script-saved">` for status, and `<textarea class="script-text"
    rows="auto-sized">` with the current text.
  - The deck driver (HEAD check of `DECK_URL`, `postMessage` slide command) is extracted from
    `rehearsal.ts` into a small shared `rehearsalDeck.ts` (`DECK_URL`, `deckAvailable():
    Promise<boolean>`, `showDeckSlide(iframe, n)`), used by both views; `rehearsal.ts` keeps
    its own load/visibility state.
- Behaviour per textarea, wired by the view module:
  - On `input`: the word count updates from `normalizeScriptText(value).split(/\s+/)`
    (0 for empty); the status clears.
  - On `blur` and on Ctrl+Enter (also Cmd+Enter): if `normalizeScriptText(value)` equals the
    saved text, nothing happens; if `blockBreakingLine(value)` or the normalised text is empty,
    the status shows the refusal (`BLOCK_BREAKING_LINE` / "O texto não pode ficar vazio.")
    in red and the text stays; otherwise `actions.save(n, normalised)` is called with the
    field disabled, then the saved text, word count and status "✓ salvo HH:MM" (local time)
    are set from the receipt. A 409 whose `detail` equals `SAME_TEXT` ("texto igual ao atual",
    exported from `rehearsalApi.ts` as the duplicate-segment text is) counts as saved: the
    server already has it. Any other error (including the 409 "Há um ensaio em andamento.")
    shows its message in red and keeps the text; blur again or Ctrl+Enter retries, and a
    repeated failure repeats the message (no backoff: each attempt is the user's).
  - Esc restores the textarea to the saved text and clears the status; the blur that follows
    finds the text unchanged and does nothing. Keys are ignored while the field is disabled.
  - A save in flight blocks a second save of the same slide (the field is disabled); other
    slides are independent.
- `rehearsal.ts`: `show("script")` loads the script (`getScript`), checks the deck, hides
  setup/take/report, shows a `#rehearsal-script-review` container filled by
  `renderScriptReview`; `hide()` clears it and disconnects the observer (the view module
  returns a `dispose()` for that). Script load failure shows the server's message in
  `#rehearsal-status` as the setup view does.
- Styles in `styles.css` under `.rehearsal-script-review`: rows as a two-column grid
  (`220px 1fr`), thumbs at 16:9, textarea in the script's serif face, status in muted/green/red,
  stacking under 1020 px.

### Tests

- `tests/test_rehearsal_db.py`: nullable `session_id` round-trip; an old database with
  `NOT NULL` is rebuilt keeping its rows and the index, with foreign keys on, and `connect`
  stays idempotent on the rebuilt file; `latest_texts` orders a review edit
  after an older session edit by id.
- `tests/test_rehearsal_service.py`: `edit_script_slide` records before/after, refuses
  empty, invalid and unchanged text, 409 while a session is recording (and accepts once it is
  finished or abandoned), 404 on a slide outside the script; a take started after a
  review edit snapshots the new text and its report lists no edits.
- `tests/test_rehearsal_api.py`: the PUT route happy path and the four error codes.
- `frontend/src/rehearsalScriptView.test.ts` (vitest, jsdom): render, blur save, Ctrl+Enter
  save, unchanged text no call, refusal copy, Esc restore, 409 treated as saved.
- `frontend/e2e/rehearsal.spec.ts`: one browser test on the mocked API: open
  `#rehearsal-script`, edit slide 2, blur, see "✓ salvo", `PUT` body checked.

### Docs

CLAUDE.md: extend the living-script sentence with "or in the review view (`#rehearsal-script`)"
and add milestone R3. No new env var.

## Left to the builder

Row auto-sizing of the textarea; exact spacing; whether the observer unloads frames that leave
the viewport (not required); the HH:MM formatter (reuse `shortDate`'s padding helper or inline).

## Calls made after the builder check

- A review-view save is refused (409) while a take is recording. Reason above.
- Migration detection via `PRAGMA table_info` `notnull`, not text matching.
- The 409 for unchanged text is told apart by its `detail` string, as the client already does
  for duplicate segments; no error-code field is added.
- Retry on every blur after a failed save, no backoff.
