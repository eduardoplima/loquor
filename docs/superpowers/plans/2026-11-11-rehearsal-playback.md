# Rehearsal Playback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let the owner listen to a whole rehearsal take from its report, start to end, and jump to any slide; and make the script review page reachable from anywhere in the rehearsal view.

**Architecture:** Each take is stored as one raw WAV per slide part (`rehearsal_segments.raw_wav_path`, 48 kHz as captured). A new route serves a segment's raw audio; the report lists each slide's segments with their durations. The frontend builds a playlist from the report (segments in slide/part order with cumulative offsets) and plays it through one `<audio>` element, chaining the next segment on `ended`, with a label naming the slide being heard and a ▶ per slide row to jump there. No server-side concatenation, no new storage.

**Tech Stack:** Python 3.12 / FastAPI (`FileResponse`, range requests supported by the installed Starlette) / pytest; TypeScript / Vite / vitest (node, no jsdom) / Playwright UI config (all `/api` mocked).

**Spec:** Decided in chat on 2026-11-11 (owner opted out of brainstorming questions): "play no ensaio inteiro" from the report; a link to the whole-script editor must be reachable. Design choices below are the controller's and are stated to the owner in the final report.

## Global Constraints

- Audio never leaves the machine: the audio route serves local files to the local page only.
- The raw capture is what is served (`raw_wav_path`); the 16 kHz analysis WAV is never used for listening.
- Frontend minimal: plain TypeScript, no framework, no new dependency; Portuguese copy only in rehearsal modules, never in `i18n.ts`.
- The take's recording behaviour and the existing report sections are unchanged.
- Commit style: lowercase imperative subject, no trailers, no attribution lines.
- Every task ends green: Task 1 `uv run pytest -q && uv run ruff check . && uv run mypy`; Task 2 `cd frontend && npm test && npm run build && npm run test:ui`.
- Work continues on branch `script-review` (unmerged; the owner integrates once).

## Review Focus

1. A segment whose raw file was deleted from disk: the route answers 404 with a clear message, never a 500 or a hung response (Task 1 test).
2. A segment id that belongs to another session: 404 (Task 1 test).
3. A slide never recorded (`analysis_status: "none"`) sits in the middle of the playlist: playback skips it and the label moves to the next recorded slide (Task 2 `nextIndex`/`buildPlaylist` tests).
4. A segment whose analysis failed still has audio: it is in the playlist (Task 2 `buildPlaylist` test).
5. The report re-renders while playing (polling): the player keeps its position and does not restart (Task 2: the player is attached once per report element and survives re-render; browser test asserts the audio element identity and `src` persist across a poll re-render).

---

### Task 1: Segment audio route and segment durations in the report

**Files:**
- Modify: `src/loquor/rehearsal/report.py` (`SegmentRef` at ~37, its construction at ~130)
- Modify: `src/loquor/rehearsal/service.py` (new method near `reanalyze_segment`)
- Modify: `src/loquor/rehearsal/routes.py` (new route near `reanalyze_segment`)
- Test: `tests/test_rehearsal_api.py`, `tests/test_rehearsal_report.py`

**Interfaces:**
- Produces: `SegmentRef(id, part, analysis_status, duration_ms: int)`; `RehearsalService.segment_audio(conn, session_id, segment_id) -> Path` (raises `RehearsalNotFound` when the session or segment is missing, the segment is not this session's, or the raw file no longer exists: message `Áudio do trecho {segment_id} não encontrado.`); route `GET /api/rehearsal/sessions/{session_id}/segments/{segment_id}/audio` → `FileResponse(path, media_type="audio/wav")`, 404 through `_http`.

- [ ] **Step 1: Write the failing tests**

In `tests/test_rehearsal_api.py` (helpers `make_client`, `post_segment`, `SPEECH` exist):

```python
def test_segment_audio_serves_the_raw_capture(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        seg = post_segment(client, sid, 1).json()["segment_id"]
        resp = client.get(f"/api/rehearsal/sessions/{sid}/segments/{seg}/audio")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("audio/wav")
        assert resp.content == SPEECH  # the bytes as uploaded, not the 16 kHz analysis copy
        report = client.get(f"/api/rehearsal/sessions/{sid}/report").json()
    [ref] = report["slides"][0]["segments"]
    assert ref["id"] == seg
    assert ref["duration_ms"] > 0


def test_segment_audio_not_found_cases(tmp_path: Path) -> None:
    with make_client(tmp_path) as client:
        sid = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        seg = post_segment(client, sid, 1).json()["segment_id"]
        other = client.post("/api/rehearsal/sessions", json={}).json()["id"]
        assert client.get(f"/api/rehearsal/sessions/{other}/segments/{seg}/audio").status_code == 404
        assert client.get(f"/api/rehearsal/sessions/{sid}/segments/999/audio").status_code == 404
        assert client.get(f"/api/rehearsal/sessions/999/segments/{seg}/audio").status_code == 404
        raw = next((tmp_path / "data" / "rehearsal-recordings").glob("*.raw.wav"))
        raw.unlink()
        gone = client.get(f"/api/rehearsal/sessions/{sid}/segments/{seg}/audio")
        assert gone.status_code == 404
        assert "não encontrado" in gone.json()["detail"]
```

(Check where `make_client` puts recordings: `create_app(tmp_path / "data", ...)`; adjust the glob root to the actual rehearsal recordings directory the app uses, found by reading `app.py`.)

In `tests/test_rehearsal_report.py`, extend an existing `build_report` test (or add one) so that `report.slides[k].segments[0].duration_ms == <that segment's duration_ms>`.

- [ ] **Step 2: Run to verify they fail**

Run: `uv run pytest tests/test_rehearsal_api.py tests/test_rehearsal_report.py -q -k "segment_audio or duration"`
Expected: FAIL (404 route missing / `duration_ms` key error).

- [ ] **Step 3: Implement** per the Interfaces block. `segment_audio` uses `db.get_segment`, checks `segment.session_id == session_id`, then `Path(segment.raw_wav_path).is_file()`.

- [ ] **Step 4: Verify** `uv run pytest -q && uv run ruff check . && uv run mypy` — all green.

- [ ] **Step 5: Commit**

```bash
git add src/loquor/rehearsal/report.py src/loquor/rehearsal/service.py src/loquor/rehearsal/routes.py tests/test_rehearsal_api.py tests/test_rehearsal_report.py
git commit -m "rehearsal: serve a segment's raw audio and list segment durations in the report"
```

---

### Task 2: Whole-take player in the report, and the review link everywhere

**Files:**
- Create: `frontend/src/rehearsalPlayer.ts`, `frontend/src/rehearsalPlayer.test.ts`
- Modify: `frontend/src/rehearsalApi.ts` (`SlideReport.segments` gains `duration_ms: number`; `export const segmentAudioUrl = (sessionId: number, segmentId: number) => \`${BASE}/sessions/${sessionId}/segments/${segmentId}/audio\``)
- Modify: `frontend/src/rehearsalReport.ts` (player slot after the totals; a ▶ button per slide row; `renderRehearsalReport` attaches the player)
- Modify: `frontend/src/rehearsal.ts` (header link visibility in `render()`)
- Modify: `frontend/index.html` (move `#rehearsal-review` into the header; add a "← Ensaio" link to the review page header)
- Modify: `frontend/src/rehearsalScriptView.ts` (`headerHtml` gains `<a href="#rehearsal">← Ensaio</a>` before the title)
- Modify: `frontend/src/styles.css`, `frontend/e2e/rehearsal.spec.ts`, `frontend/src/rehearsalReport.test.ts`, `frontend/src/rehearsalScriptView.test.ts`
- Modify: `CLAUDE.md` milestone line R3 (append ", take playback")

**Interfaces:**
- Consumes: Task 1 `segments[].duration_ms`, the audio route.
- Produces in `rehearsalPlayer.ts`:
  - `export interface PlaylistItem { segment_id: number; slide_n: number; title: string; part: number; duration_ms: number; offset_ms: number; url: string }`
  - `export function buildPlaylist(report: RehearsalReport): PlaylistItem[]` — every segment of every slide in report order (slides in order, parts in order), regardless of `analysis_status` (failed analysis still has audio); slides with no segments contribute nothing; `offset_ms` is the sum of earlier items' durations; `url` from `segmentAudioUrl(report.session_id, segment_id)`.
  - `export function firstIndexOfSlide(playlist: PlaylistItem[], slide_n: number): number` (−1 when the slide has no audio).
  - `export function playerLabel(playlist: PlaylistItem[], index: number, positionMs: number): string` — `Tocando S<n> — <title>[ · parte <p>] · m:ss / m:ss` where the first clock is `offset_ms + positionMs` and the second the playlist total; for an empty playlist `Sem áudio gravado nesta tomada.`.
  - `export function playerHtml(): string` — `<div class="rehearsal-player"><button type="button" class="rehearsal-play" aria-label="Tocar o ensaio">▶ Tocar o ensaio</button><span class="rehearsal-player-label" role="status"></span><audio class="rehearsal-audio" preload="none"></audio></div>`.
  - `export function attachPlayer(root: HTMLElement, playlist: PlaylistItem[]): { playSlide(slide_n: number): void; dispose(): void }` — wires the button (toggles play/pause; text `⏸ Pausar` while playing, `▶ Tocar o ensaio` otherwise), sets `audio.src` to the current item's url on demand, chains to the next item on `ended` (stops after the last and resets the label to the start), updates the label on `timeupdate`, and shows `Falha ao carregar o áudio do S<n>.` in the label on `error` then advances to the next item. `playSlide(n)` jumps to `firstIndexOfSlide` and plays (no-op when −1).
- `rehearsalReport.ts`: `totalsHtml` unchanged; a new `playerSlot` rendered between the totals and the checkpoints; `slideRow` gets a `<button class="rehearsal-play-slide" type="button" data-slide="n" aria-label="Ouvir S<n>">▶</button>` in the title cell when the slide has at least one segment; `renderRehearsalReport` builds the playlist, calls `attachPlayer`, and wires each `.rehearsal-play-slide` to `playSlide`. **Re-render rule (Review Focus 5):** `renderRehearsalReport` must keep the existing `<audio>` element and its state across re-renders of the same report element: it keeps the previous `.rehearsal-player` node (detach before `innerHTML =`, re-insert after) when the previous render's `session_id` matches; the returned handle is kept on the container via a module-level `WeakMap<HTMLElement, {sessionId, player}>`.
- `rehearsal.ts` `render()`: `el("rehearsal-review").hidden = busy()` (the link lives in the header now, so it shows on setup, report and sessions list; hidden during a take).

- [ ] **Step 1: Write the failing unit tests** (`frontend/src/rehearsalPlayer.test.ts`; build a minimal `RehearsalReport` the way `rehearsalReport.test.ts` does, with `session_id: 9` and three slides: S1 one segment id 11 of 4000 ms; S2 no segments (`analysis_status: "none"`); S3 two segments id 31 part 1 3000 ms `done` and id 32 part 2 2000 ms `failed`):

```ts
describe("buildPlaylist", () => {
  it("lists every recorded segment in slide/part order with cumulative offsets", () => {
    const items = buildPlaylist(report);
    expect(items.map((i) => [i.segment_id, i.slide_n, i.part, i.offset_ms])).toEqual([
      [11, 1, 1, 0],
      [31, 3, 1, 4000],
      [32, 3, 2, 7000],
    ]);
    expect(items[0].url).toBe("/api/rehearsal/sessions/9/segments/11/audio");
  });
  it("finds a slide's first item", () => {
    const items = buildPlaylist(report);
    expect(firstIndexOfSlide(items, 3)).toBe(1);
    expect(firstIndexOfSlide(items, 2)).toBe(-1);
  });
});

describe("playerLabel", () => {
  it("names the slide and part with the take-wide clock", () => {
    const items = buildPlaylist(report);
    expect(playerLabel(items, 2, 500)).toBe("Tocando S3 — Conclusão · parte 2 · 0:08 / 0:09");
    expect(playerLabel(items, 0, 0)).toBe("Tocando S1 — Abertura · 0:00 / 0:09");
    expect(playerLabel([], 0, 0)).toBe("Sem áudio gravado nesta tomada.");
  });
});
```

(`0:08` = (7000 + 500) ms rounded down to seconds; total 9000 ms → `0:09`. Part is shown only when the slide has more than one segment.)

In `rehearsalReport.test.ts`: `slidesHtml` renders `.rehearsal-play-slide[data-slide="1"]` for a slide with a segment and none for a slide with `segments: []`. In `rehearsalScriptView.test.ts`: `headerHtml` contains `<a href="#rehearsal">← Ensaio</a>`.

- [ ] **Step 2: Run to verify they fail**: `cd frontend && npx vitest run src/rehearsalPlayer.test.ts src/rehearsalReport.test.ts src/rehearsalScriptView.test.ts` — FAIL (module/markup missing).

- [ ] **Step 3: Write the failing browser tests** in `frontend/e2e/rehearsal.spec.ts`. Add `duration_ms: 4000` to every mocked segment, and to `mock()`: `**/api/rehearsal/sessions/9/segments/*/audio` → `route.fulfill({ status: 200, contentType: "audio/wav", body: silentWav })` where `silentWav` is a 44-byte header plus 1600 zero bytes built in the test file (`Buffer`), i.e. ~0.05 s of 16 kHz mono silence.

```ts
test("the report plays the take: play button, slide jump, and the player survives a poll re-render", async ({ page }) => {
  let polls = 0;
  const seen = await mock(page);
  await page.route("**/api/rehearsal/sessions/9/report", (route) => {
    polls += 1;
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ...report, analysis_pending: polls < 2 ? 1 : 0 }) });
  });
  await page.goto("/#rehearsal-report=9");
  const player = page.locator("#rehearsal-report .rehearsal-player");
  await expect(player).toBeVisible();
  await expect(player.locator(".rehearsal-player-label")).toHaveText("");
  await page.locator('#rehearsal-report .rehearsal-play-slide[data-slide="3"]').click();
  await expect(player.locator("audio")).toHaveAttribute("src", /\/sessions\/9\/segments\/3\/audio$/);
  await expect(player.locator(".rehearsal-player-label")).toContainText("Tocando S3 — Conclusão");
  await expect.poll(() => polls).toBeGreaterThanOrEqual(2); // the report re-rendered once meanwhile
  await expect(player.locator("audio")).toHaveAttribute("src", /\/segments\/3\/audio$/); // same element, same position
  await page.locator("#rehearsal-report .rehearsal-play").click(); // toggles to pause
  await expect(page.locator("#rehearsal-report .rehearsal-play")).toHaveText("▶ Tocar o ensaio");
  expect(seen.calls.filter((c) => c.includes("/audio")).length).toBeGreaterThanOrEqual(1);
});

test("the review link is in the header on the report and the review page links back", async ({ page }) => {
  await mock(page);
  await page.goto("/#rehearsal-report=9");
  await page.locator("#rehearsal-review").click();
  await expect(page).toHaveURL(/#rehearsal-script$/);
  await page.locator("#rehearsal-script-review a[href='#rehearsal']").click();
  await expect(page).toHaveURL(/#rehearsal$/);
  await expect(page.locator("#rehearsal-start")).toBeVisible();
});
```

(Playwright's chromium is launched with `--autoplay-policy=no-user-gesture-required` only if the config sets it; a click precedes every `play()` here, so no config change is needed. If the audio `src` assertion on the first test is flaky because `play()` rejects on the tiny WAV, assert the `src` and label only, which are set synchronously before `play()`.)

- [ ] **Step 4: Run to verify they fail**: `cd frontend && npx playwright test --config playwright.ui.config.ts rehearsal.spec.ts -g "plays the take|review link"` — FAIL.

- [ ] **Step 5: Implement** in this order: `rehearsalApi.ts`, `rehearsalPlayer.ts`, `rehearsalReport.ts`, `rehearsalScriptView.ts`, `index.html` + `rehearsal.ts`, `styles.css` (`.rehearsal-player` one row: button, label; `.rehearsal-play-slide` small inline button), `CLAUDE.md`.

- [ ] **Step 6: Verify** `cd frontend && npm test && npm run build && npm run test:ui` — all green, existing tests untouched except the mocked segment shape.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/rehearsalPlayer.ts frontend/src/rehearsalPlayer.test.ts frontend/src/rehearsalApi.ts frontend/src/rehearsalReport.ts frontend/src/rehearsalReport.test.ts frontend/src/rehearsalScriptView.ts frontend/src/rehearsalScriptView.test.ts frontend/src/rehearsal.ts frontend/index.html frontend/src/styles.css frontend/e2e/rehearsal.spec.ts CLAUDE.md
git commit -m "rehearsal: play the whole take from the report and reach the script review from anywhere"
```
