# Rehearsal: a living script, edited during pauses

Date: 2026-11-10. Extends the rehearsal view (`docs/superpowers/specs/2026-11-09-rehearsal-design.md`).

## Intent

The owner rehearses a 35-slide defense from a written script. While speaking, sentences turn
out not to work; today the fix means leaving the app, editing the `.md`, and losing the thread.
They want to pause, type the change into the script on screen, resume, and have every later
take start from the changed text, so that over the rehearsals the script converges on its
final version. At the end, they download that version as the same `.md`. The report shows,
per slide, the text before the take, the text after it, and what was actually said, next to
the cadence and fluency numbers.

Decisions the owner made (in conversation, 2026-11-10):

- Editing happens **only while paused**, and only on the **current slide**. Targets (⏱) and
  checkpoints never change. What was already said stays as said: audio and transcript are
  untouched, only the script changes.
- The script pane itself becomes editable (no side-by-side editor).
- The living script lives in **`rehearsal.db`**. The `.md` on disk is the seed, read once; the
  app never writes it and **ignores later changes to it**. "Baixar roteiro" produces the
  `.md` for the owner to put wherever they like.
- The report shows **three columns** per slide: before the take, final, spoken. No inline diff.
- "Fluency" means the language-independent acoustic set; the owner accepted adding mean
  length of run and speech rate counted in syllable nuclei.

## Goals, non-goals, anti-goals

Goals: edit-in-place during a pause; edits persist across takes; `.md` download in the
original format; report with before/final/spoken per slide plus the acoustic fluency numbers;
discourse feedback judged against the final text of that take.

Non-goals: editing other slides, titles, targets or checkpoints; editing outside a pause or
outside a take; undo beyond "Esc discards the current unsaved edit"; merging external edits
of the `.md` back in; a full history browser (the per-session edit log is enough).

Anti-goals: writing to `loquor.db` or sharing any axis with the three modes (the rehearsal
stays on its own database and report); re-reading the `.md` after the seed (the owner's
explicit instruction); mean length of run computed from ASR words and text syllables (English
tooling; the rehearsal is Portuguese and uses nuclei only).

## Constraints

- Everything in `src/loquor/rehearsal/` and the rehearsal frontend files; the mode invariant
  in CLAUDE.md is untouched structurally (no row in `sessions`, no shared report).
- Portuguese copy, hard-coded in the rehearsal frontend files as today.
- The seed script and any text the owner types stay local except through the existing
  feedback call (`claude -p`), which already sends script and transcript text.
- Existing `rehearsal.db` files must keep working: new tables and one nullable column, no
  rebuild. Old sessions have no edits; their report shows before == final.

## How it works

### The living script (backend)

Two new tables in `rehearsal.db`:

```
rehearsal_scripts(id, source_path UNIQUE, markdown TEXT NOT NULL, seeded_at)
rehearsal_slide_edits(id, script_id FK, session_id FK, slide_n, part, elapsed_ms,
                      before_text, after_text, created_at)
```

and `rehearsal_sessions.script_id INTEGER REFERENCES rehearsal_scripts(id)` (nullable; added
with `ALTER TABLE` when missing).

- **Seeding.** On `GET /api/rehearsal/script` and on session start, the service looks up the
  working copy by the configured path. Missing: read the file, parse it (the existing
  validation applies), store its raw markdown. Present: the file is not opened at all. A
  different configured path is a different talk: it gets its own working copy and its own
  edits.
- **Current script** of a working copy = `parse_script(markdown)` with each slide's text
  replaced by the `after_text` of the latest edit for that slide (across all sessions of that
  working copy, by edit id), `word_count` recomputed. `GET /script` returns this.
- **Session snapshot.** `start` stores `script_json` = the current script at that moment (as
  today) and `script_id`. That snapshot is "antes do ensaio".
- **An edit.** `POST /api/rehearsal/sessions/{id}/edits` with
  `{slide_n, part, elapsed_ms, text}`. Rules: session must be `recording` (409 otherwise);
  `slide_n` within the snapshot; `text` stripped non-empty (422); `before_text` is the
  session's latest text for that slide (snapshot, or the session's previous edit of it);
  `text == before_text` is refused with 409 `"texto igual ao atual"` (the client never sends
  it; a server refusal makes a client bug visible). Returns 201
  `{edit_id, slide_n, text, word_count}`.
- **Final script of a session** = snapshot with that session's edits applied in id order.
  The report, the metrics' `words_scripted` and the feedback request all use the final
  script of the session, never the current working copy (a later take's edits must not
  rewrite an older report).
- **Download.** `GET /api/rehearsal/script/download` returns `text/markdown; charset=utf-8`
  as an attachment named after the seed file. Body = `render_script(markdown, texts)`: the
  seed markdown with, for each edited slide only, the lines between its header and the next
  `## ` or `---` line replaced by the current text followed by one blank line. Everything
  else (preamble, checkpoints, unedited blocks with their stray quotes, the trailing
  questions section) is byte-for-byte the seed. Property: parsing the rendered file gives the
  current script. 404 when no script is configured.

### Fluency numbers (backend, pure)

Added to `SlideMetrics` and `Totals`, all from syllable nuclei timestamps (already stored per
segment) and the stored intervals, so recomputable at another threshold:

- `speech_rate_nuclei_per_s`: nuclei over the trimmed speaking window (pauses included,
  → transitions excluded), per slide; pooled as sum of nuclei over sum of windows.
- `mean_run_nuclei` and `runs`: a run is the stretch between two pauses (silences at or over
  the threshold inside the trimmed window of one part; a part boundary ends a run); runs with
  no nucleus are dropped; mean = nuclei / runs per slide, pooled as total nuclei / total runs.
- The existing `articulation_nuclei_per_s` (nuclei over phonation) stays. The metrics
  module docstring is updated: these are the acoustic speed measures, not the Mode B
  word-based ones, and they stay on the rehearsal's own axis.

### Report (backend)

`SlideReport` gains `text_before`, `text_after`, `edited: bool` and
`edits: [{id, part, elapsed_ms, created_at}]`; `RehearsalReport` gains `slides_edited`.
`words_scripted` comes from `text_after`.

### The take (frontend)

Phase machine: `paused` gains a sibling `editing` (`paused --EDIT--> editing`,
`editing --EDIT_DONE--> paused`). Every other transition is unchanged; `editing` accepts no
other event (the view leaves it first).

- **Pause** (Space while recording) cuts the part as today, then shows the slide's text in a
  `<textarea>` in the script pane, focused, cursor at the end: phase `editing`.
- **Inside the textarea** every key is ordinary typing (Space, →, letters). **Esc** leaves
  the textarea: if the text changed and is non-blank, the edit is queued (see below) and the
  pane's text for this slide becomes the new text; phase `paused`. A blank text is not saved
  (status line says so) and the previous text stays.
- **Paused** (textarea unfocused, still visible): Space saves any unsaved change the same
  way and resumes; Esc twice ends the take as today, with the unsaved change saved first;
  clicking into the textarea goes back to `editing`. → does nothing.
- **"Retomar"** button (visible while paused or editing): same as Space while paused.
  "Encerrar" while editing or paused saves first, then finishes.
- **Resume** replaces the textarea with the rendered text (the new version); the next pause
  of the same slide (next part) edits the latest text.
- **Sending.** Edits travel in the same sequential queue as the audio parts, in order, with
  the same retries: `UploadQueue` becomes generic over its item (`{kind: "segment", ...} |
  {kind: "edit", slide, part, elapsedMs, text}`), so an edit is sent after the part it
  follows and `drain()` at finish covers it. The status line counts them with "enviando N" /
  "falhou N". A refused edit (4xx) is reported like a refused part.
- The keyboard hint line adds: `Esc` sai da edição; the pause state copy says
  "Pausado · editando" / "Pausado".

### Report (frontend)

- Header gains "N slides editados nesta tomada" and a link **Baixar roteiro atual (.md)**
  (`<a href="/api/rehearsal/script/download" download>`); the same link sits in the setup
  panel under the summary line.
- Each slide row is followed by a `texts` row with three cells: "Antes do ensaio" (text),
  "Roteiro final" (text, or "sem edição nesta tomada" muted when `edited` is false), "O que
  você disse" (transcript, or the status text: não gravado / pulado / sem transcrição /
  analisando…). Edited slides show "Editado N× (aos m:ss, parte k; …)" above the texts.
  These rows replace today's collapsed "Transcrição" row.
- Slide and totals rows add "núcleos/s" (speech rate) and "corrida média" (mean run in
  nuclei) next to the existing columns.

## Acceptance

- Pause on S2 of the fixture, type an extra sentence, Esc, Space: the pane shows the new
  text; the mocked API saw `POST …/edits` with `slide_n: 2, part: 1` and the text; finish;
  the report shows the three columns for S2 with the before and final texts, "1 slide
  editado", and the download link.
- A second session started after that edit shows the edited text on S2 from the start
  (`GET /script` and the session snapshot both carry it).
- `GET /script/download` after the edit parses back (with `parse_script`) to the current
  script, and the unedited blocks are identical to the seed bytes.
- Editing the seed `.md` after the seed changes nothing in the app.
- Old `rehearsal.db` (sessions without `script_id`) still serves its reports, with
  before == final on every slide.
- `uv run pytest`, `ruff`, `mypy`, `npm test`, `npm run build`, `npm run test:ui` green.

## Calls made after the builder check

- **Edits from abandoned takes count.** The current script takes the latest edit per slide
  across all sessions of the working copy, whatever their status: an edit the owner saved is
  an edit. `abandon` touches no edit.
- **Typed text is normalised, not trusted.** The edit endpoint applies the parser's body
  rules to `text` (strip, drop one edge `"` on each side, collapse runs of blank lines) and
  compares the result with `before_text`; a text with a line starting with `## ` or equal to
  `---` is refused with 422 and a Portuguese message (the client shows it and keeps the
  textarea). This is what keeps the download round trip exact.
- **`elapsed_ms`** is the take clock at the moment of the pause: recording time, pauses
  excluded, the number on screen. It shares no origin with `client_started_ms` (which is
  `performance.now()` of the page).
- **Several parts, one edit.** Metrics and feedback use the session's final text for the
  whole slide, as the owner chose. The feedback request marks an edited slide with
  "(roteiro editado durante esta tomada)" after its ROTEIRO label so the coach knows part of
  it was spoken against an earlier wording; the prompt text is otherwise unchanged.
- **Reseeding is manual.** To start over from the file: delete the working copy's row in
  `rehearsal_scripts` (its edits cascade); the next `GET /script` reseeds. Pointing
  `LOQUOR_REHEARSAL_SCRIPT` at another file makes a new working copy. Stated in CLAUDE.md's
  rehearsal paragraph in one line.
- **Queue failures.** The queue keeps going past a failed item, as today; a failed or
  refused edit is reported in the same count and blocks finish the same way ("Tentar de
  novo" / "Encerrar sem os trechos" also covers edits).
- **Path identity** is the resolved path (`Path.resolve()`); a moved or renamed file is a
  new talk with a fresh working copy.

## Left to the builder

Exact table DDL beyond the columns above; the pure helpers' names; where the migration check
lives (`db.connect`); textarea sizing and styling (it keeps the script pane's typography);
the exact Portuguese wording of status messages; whether `speech_rate_nuclei_per_s` is null
when the window is empty (it is, like the other ratios).
