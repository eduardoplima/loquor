# JURIX drills: design

## Context

Eduardo presents paper 218 at JURIX 2026 (Toulouse) as a talk and a poster, in English. Loquor
(`/Users/eduardo/Dev/loquor`) already has the pieces for pronunciation work, but no flow that takes
a fixed reference text and returns phoneme-level feedback:

- Read-aloud (Mode A) only gives a word diff; `POST /api/recordings/{id}/pronunciation` returns 409
  for read-aloud sessions (`src/loquor/app.py:553-607`).
- The English assessor (`src/loquor/pronunciation/engine.py`) force-aligns a transcript, but only for
  clips of 0.25–30 s, and returns `not_assessed` for the **whole clip** if any word is missing from
  CMUdict (`engine.py:130-133`). Numbers must be spelled out. Jargon such as "BERTimbau",
  "DeepSeek", "decicontas" would block every sentence that contains it.
- The timed rehearsal (`src/loquor/rehearsal/`, `frontend/src/rehearsal*.ts`) is hard-wired to pt-BR
  and to a single script.

Source of truth for content: `docs/review_jurix/paper_decicontas_jurix.tex` (release 1.3.0 numbers)
and `poster/poster.html` in `/Users/eduardo/Dev/decicontas.br`. No English talk material exists yet.

Decisions taken with the owner: talk length unknown → write for **15 min with marked cuts down to
≈ 10**; drills = **terms, numbers, sentences with phoneme scores, and a timed English rehearsal**;
poster pitch in **1 min and 3 min** versions.

Outcome: a `#jurix` tab where each term, number phrase and script sentence can be heard, recorded
and scored per word and per phoneme, plus timed run-throughs of the three scripts.

## Design

### Content lives with the paper, loaded through one env var

`LOQUOR_JURIX_DIR=/Users/eduardo/Dev/decicontas.br/docs/jurix/talk` (same pattern as
`LOQUOR_REHEARSAL_SCRIPT`; `docs/` is outside git in decicontas.br, like the defence roteiro).

| File | Content |
|---|---|
| `talk.md`, `pitch_1min.md`, `pitch_3min.md` | Scripts in the existing rehearsal format (`## S1 — Title · ⏱ 0:35`), parsed by `rehearsal/script.py:parse_script` unchanged. Text in Appendix A. |
| `qa.md` | Short answers to likely questions, same format (drilled as sentences, not rehearsed). |
| `terms.tsv` | `term⇥category⇥note` (Appendix B). |
| `numbers.tsv` | `display⇥spoken` number phrases (Appendix C). |
| `say.tsv` | `display token⇥spoken form`, e.g. `0.871⇥zero point eight seven one`, `GPT-4.1⇥G P T four point one`, `TCE/RN⇥T C E R N`, `IoU⇥I O U`, `95%⇥ninety-five percent`. Applied longest-match-first to get the text that is aligned and synthesised. |
| `lexicon.tsv` | `word⇥ARPAbet` for words outside CMUdict (Appendix D). |

**Content lint (pure, runs at load and as a test):** after `say.tsv` substitution every token of
every drill item must resolve in CMUdict ∪ `lexicon.tsv`, every lexicon phone must be in
`lexicon.PHONE_IDS`, and every sentence must be ≤ 45 words (keeps clips under 30 s). The loader
reports all offending tokens at once; the tab shows the list instead of drills when the lint fails.

### Backend: new package `src/loquor/jurix/`, own DB, own router

Mirrors how the rehearsal was added (own `rehearsal.db`, own routes, no shared axis). JURIX drill
scores are a new axis: scripted read-aloud with phoneme scoring. They never appear in drill trends,
game reports or any shared score (CLAUDE.md invariant).

- `content.py` (pure): load the directory, split script bodies into sentences, apply `say.tsv`,
  lint, build `DrillItem(id, kind: "term"|"number"|"sentence", source, block_n, display, spoken)`.
  `id` = short hash of `kind + spoken`, so an edited sentence is a new item.
- `pronunciation/lexicon.py`: `targets(transcript, extra=None)` consults a supplemental
  `Mapping[str, list[list[str]]]` before CMUdict. `LocalPronunciationAssessor` takes
  `extra_lexicon` in its constructor, so the `PronunciationAssessor` Protocol and the fakes in
  `tests/fakes.py` are unchanged. `create_app` passes the JURIX lexicon when the dir is configured.
- `db.py`: `data/jurix.db`, one table `jurix_attempts(id, item_id, kind, source, spoken,
  created_at, wav_path, duration_ms, model_version, score, result_json)`; raw per-phone data kept
  (convention: never store only the aggregate).
- `routes.py`, prefix `/api/jurix`:
  - `GET /content` → items grouped by kind/source/block, each with attempts, last and best score;
    or `{lint_errors: [...]}`.
  - `GET /items/{id}/model` → WAV of the spoken form via the existing
    `SpeechSynthesizer` (`game/tts.py`; Kokoro when installed, eSpeak fallback), cached under
    `data/jurix-speech/`.
  - `POST /items/{id}/attempts` (multipart `audio`, `capture_meta`) → reuses
    `audio.capture.verify_capture_settings` and `audio.normalize.normalize_to_analysis_wav`,
    rejects > 30 s, runs `assessor.assess(wav, item.spoken)` synchronously, stores, returns the
    `AssessmentResult`.
  - `GET /attempts/{id}/audio`, `GET /weak-words` (words whose mean score over their last 3
    attempts is lowest; top 20).
- Timed rehearsal in English: add `RehearsalProfile(language, crutch_words, feedback_prompt,
  messages)` to `rehearsal/` with the current pt values as the default profile, and turn
  `routes.py` into a router factory taking a prefix. JURIX mounts one `RehearsalService` per script
  at `/api/jurix/rehearsal/{talk|pitch-1|pitch-3}`, each with its own
  `data/jurix-rehearsal-<slug>.db` and recordings dir (no schema change, the pt rehearsal is
  untouched). English profile: ASR language `en`, crutch words `um, uh, like, so, okay, right`,
  English feedback prompt through the existing `claude_cli` (same hosted dependency as today; off
  when `LOQUOR_REHEARSAL_FEEDBACK=''`). No deck (the existing "script only" mode).

### Frontend: `#jurix` section following the `#rehearsal` pattern

- `frontend/index.html`: nav link `JURIX` and `<section id="jurix" hidden lang="en">`.
- `frontend/src/main.ts:handleLocation`: branches `#jurix`, `#jurix-terms`, `#jurix-numbers`,
  `#jurix-sentences=<source>`, `#jurix-rehearsal=<slug>`; a `JurixViewHandle {show, hide, isBusy}`
  like `RehearsalViewHandle`; leave-while-recording guard.
- New modules `jurix.ts` (view), `jurixApi.ts` (fetch + types), `jurixItems.ts` (pure: grouping,
  progress, next-weakest ordering; vitest-covered).
- One drill card for all three kinds: display text, "Listen" (model audio through
  `wordPlayback.ts:playAudio`), "Record" (`capture.ts:openMic` + `PcmRecorder`), then the result
  rendered by the existing `speaking.ts:renderPronunciation` (per-word score, per-phone IPA,
  "Listen to my voice"). Header per list: items done / total, mean of best scores; "Weak words"
  panel links back to the term card or the sentence that contains the word.
- Rehearsal: `initRehearsal(config)` gains `{root, apiBase, strings, lang, hashPrefix}`; the pt
  strings become the default table and an English table is added. The JURIX tab instantiates it
  per script.

## Milestones (Loquor convention: stop after each and wait for review)

| | Scope | Done when |
|---|---|---|
| **J0** | Content files in `decicontas.br/docs/jurix/talk/` + number audit | every number in the scripts traced to a line of the `.tex`/poster |
| **J1** | Spec `docs/superpowers/specs/2026-11-16-jurix-drills-design.md`; lexicon extension; `jurix/` content, db, routes | pytest green on fakes; content lint passes on the real directory |
| **J2** | `#jurix` tab: terms, numbers, sentences, weak words | vitest + mocked-UI Playwright spec green; one real term and one real sentence scored in the browser |
| **J3** | English timed rehearsal (profile + router factory + `initRehearsal(config)`) | all existing rehearsal tests still green; a talk run-through produces an English report |
| **J4** | CLAUDE.md lines (command with `LOQUOR_JURIX_DIR`, milestones J1–J3), full verification | see Verification |

## Verification

- `uv run pytest`, `uv run ruff check . && uv run mypy`, `cd frontend && npm test && npm run build && npm run test:ui`.
- Content lint on the real directory: zero unresolved tokens, zero sentences over 45 words.
- Real models, in the browser (Playwright MCP, fake-mic WAV, then by hand):
  `LOQUOR_JURIX_DIR=… uv run uvicorn loquor.main:app` → `#jurix-terms`: "Listen" plays,
  recording "threshold" returns per-phone scores; a sentence containing "BERTimbau" and "0.871"
  is assessed (not `not_assessed`); a 31 s clip is refused with a clear message.
- `#rehearsal` (pt) still loads the defence script and an old report (`#rehearsal-report=4`)
  renders unchanged; `#jurix-rehearsal=pitch-1` records, finishes and shows an English report.
- JURIX attempts do not appear in `/api/trends/*` or in `sessions`.

---

## Content drafts

The scripts, term list, number phrases and lexicon draft live with the paper, in the directory
named by `LOQUOR_JURIX_DIR`; they are not part of this repository.
