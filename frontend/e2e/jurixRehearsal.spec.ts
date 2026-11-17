import { expect, test, type Page } from "@playwright/test";

// The timed English run-through of a JURIX script (`#jurix-rehearsal=<slug>`) against a fully
// mocked API: the same rehearsal view as `#rehearsal`, a second instance with its own DOM,
// routes, hashes and English copy. Also: the unavailable states, the guard when switching
// script mid-take, and the defence rehearsal still in Portuguese after a JURIX visit.

const enScript = {
  title: "Pitch, 1 min",
  slides: [
    { n: 1, title: "Hook", target_s: 20, text: "We read court decisions.\n\nAll of them.", word_count: 7 },
    { n: 2, title: "Result", target_s: 40, text: "The best model reaches 0.871.", word_count: 5 },
  ],
  checkpoints: [{ slide_n: 2, at_s: 20 }],
  total_target_s: 60,
};

const ptScript = {
  title: "Ensaio de teste",
  slides: [{ n: 1, title: "Abertura", target_s: 30, text: "Bom dia a todos.", word_count: 4 }],
  checkpoints: [],
  total_target_s: 30,
};

const pauses = { count: 1, total_ms: 600, mean_ms: 600, max_ms: 600, per_minute: 2, histogram: [] };

function slideReport(n: number, title: string, text: string, skipped: boolean) {
  return {
    title, transcript: skipped ? null : "we read court decisions", text_before: text, text_after: text,
    edited: false, edits: [], analysis_status: "done",
    segments: [{ id: n, part: 1, analysis_status: "done", duration_ms: 4000 }],
    timeline: skipped ? [] : [{ kind: "speech", start_ms: 0, end_ms: 4000 }],
    metrics: {
      n, target_s: 30, actual_s: skipped ? 0 : 28, delta_s: skipped ? -30 : -2,
      words_scripted: 7, words_spoken: skipped ? 0 : 7, wpm_total: skipped ? null : 110,
      wpm_speaking: skipped ? null : 125, spoken_ratio: skipped ? null : 0.9,
      phonation_ratio: skipped ? null : 0.8, articulation_nuclei_per_s: skipped ? null : 4,
      speech_rate_nuclei_per_s: skipped ? null : 3.5, mean_run_nuclei: skipped ? null : 6.5,
      runs: skipped ? 0 : 2, nuclei: skipped ? 0 : 12, pauses, long_pauses: [],
      leading_silence_ms: 0, trailing_silence_ms: 0, skipped, analysed: !skipped, recorded: true,
      speech_ms: skipped ? 0 : 4000, window_ms: skipped ? 0 : 4000,
    },
  };
}

function report(lang: "en" | "pt") {
  const script = lang === "en" ? enScript : ptScript;
  return {
    session_id: lang === "en" ? 5 : 9,
    started_at: "2026-11-17T10:00:00", finished_at: "2026-11-17T10:01:00", status: "finished",
    threshold_ms: 250, analysis_pending: 0, slides_edited: 0,
    slides: script.slides.map((s, i) => slideReport(s.n, s.title, s.text, i === 1)),
    checkpoints: [{ slide_n: 1, planned_s: 20, actual_s: 28, delta_s: 8 }],
    totals: {
      target_s: 60, actual_s: 28, delta_s: -32, words_scripted: 12, words_spoken: 7,
      wpm_total: 110, phonation_ratio: 0.8, speech_rate_nuclei_per_s: 3.5, mean_run_nuclei: 6.5, runs: 2, pauses,
      crutch_words: lang === "en" ? { um: 2 } : {}, crutch_caveat: lang === "en" ? "Estimated count." : "Contagem aproximada.",
    },
    feedback_status: "done",
    feedback: {
      overall: { strengths: ["clear"], issues: ["short"], suggestions: ["slow down"] },
      slides: [
        { n: 1, coverage: "completa", missed_points: [], digressions: [], note: "ok" },
        { n: 2, coverage: "omitida", missed_points: ["the number"], digressions: [], note: "skipped" },
      ],
    },
    feedback_error: null, feedback_model: "sonnet",
  };
}

interface Mock {
  calls: string[];
  segments: { base: string; slide_n: number; part: number }[];
  /** A status and detail every JURIX rehearsal route answers with, instead of working. */
  unavailable: { status: number; detail: string } | null;
}

const scripts = [
  { slug: "talk", title: "Talk", blocks: [{ n: 1, title: "Intro", target_s: 30 }], rehearsal: true },
  { slug: "pitch-1", title: "Pitch, 1 min", blocks: [{ n: 1, title: "Hook", target_s: 20 }, { n: 2, title: "Result", target_s: 40 }], rehearsal: true },
  { slug: "qa", title: "Q&A", blocks: [{ n: 1, title: "Data", target_s: null }], rehearsal: false },
];

async function mock(page: Page): Promise<Mock> {
  const seen: Mock = { calls: [], segments: [], unavailable: null };
  await page.route("**/rehearsal-deck/**", (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: "<!doctype html><p>deck</p>" }),
  );
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const key = `${request.method()} ${path}`;
    seen.calls.push(key);
    const json = (data: unknown, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(data) });

    if (key === "GET /api/jurix/content")
      return json({ configured: true, lint_errors: [], scripts, items: [] });
    if (key === "GET /api/jurix/weak-words") return json({ words: [] });

    const m = path.match(/^\/api\/(rehearsal|jurix\/rehearsal\/([\w-]+))(\/.*)$/);
    if (!m) return json({ detail: `unmocked ${key}` }, 404);
    const en = m[1] !== "rehearsal";
    if (en && seen.unavailable) return json({ detail: seen.unavailable.detail }, seen.unavailable.status);
    const sub = `${request.method()} ${m[3]}`;
    const id = en ? 5 : 9;
    const script = en ? enScript : ptScript;
    if (sub === "GET /script") return json(script);
    if (sub === "GET /sessions")
      return json(en ? [{ id: 4, started_at: "2026-11-16T09:00:00", finished_at: null, status: "finished",
        total_actual_s: 61, total_target_s: 60, slides_recorded: 2 }] : []);
    if (sub === "POST /sessions") return json({ id, script }, 201);
    if (sub === `POST /sessions/${id}/segments`) {
      const body = request.postDataBuffer()?.toString("latin1") ?? "";
      const meta = JSON.parse(body.match(/name="segment_meta"\r\n\r\n(\{[^\r]*\})/)![1]);
      seen.segments.push({ base: m[1], slide_n: meta.slide_n, part: meta.part });
      return json({ segment_id: seen.segments.length, slide_n: meta.slide_n, part: meta.part, duration_ms: 1000,
        capture_verification: { ok: true, problems: [] } });
    }
    if (sub === `POST /sessions/${id}/finish` || sub === `POST /sessions/${id}/abandon`) return json({ ok: true });
    if (sub === `GET /sessions/${id}/report`) return json(report(en ? "en" : "pt"));
    if (sub === "GET /script/download") return route.fulfill({ status: 200, contentType: "text/markdown", body: "# x" });
    return json({ detail: `unmocked ${key}` }, 404);
  });
  return seen;
}

const jr = (page: Page) => page.locator("#jurix .jurix-rehearsal");
const part = (page: Page, role: string) => jr(page).locator(`[data-r="${role}"]`);

async function openJurixReady(page: Page, slug = "pitch-1"): Promise<void> {
  await page.goto(`/#jurix-rehearsal=${slug}`);
  await expect(part(page, "start")).toBeEnabled();
  await expect(part(page, "status")).toContainText("Microphone ready. Press Space to start.");
}

test("the overview links the scripts that have a timed rehearsal", async ({ page }) => {
  await mock(page);
  await page.goto("/#jurix");
  const links = page.locator(".jurix-rehearsals a.jurix-rehearsal-link");
  await expect(page.locator(".jurix-rehearsals h2")).toHaveText("Timed rehearsal");
  await expect(links).toHaveCount(2); // not the Q&A
  await expect(links.nth(1)).toHaveAttribute("href", "#jurix-rehearsal=pitch-1");
  await expect(links.nth(1)).toContainText("2 blocks · ⏱ 1:00");
  await links.nth(1).click();
  await expect(page.locator("#jurix-body .jurix-listhead h2")).toHaveText("Timed rehearsal — Pitch, 1 min");
  await expect(part(page, "start")).toHaveText("Start");
});

test("a JURIX run-through: start, advance, finish, English report", async ({ page }) => {
  const seen = await mock(page);
  await openJurixReady(page);
  await expect(jr(page)).toHaveAttribute("lang", "en");
  await expect(page.locator("#rehearsal")).toBeHidden();
  await expect(jr(page).locator(".rehearsal-sessions")).toContainText("2/2 blocks · 1:01 of 1:00");
  await expect(part(page, "deck-note")).toHaveText("No slide deck for this script: the text only.");
  await expect(jr(page).locator(".rehearsal-keys")).toContainText("Space");
  await expect(part(page, "progress")).toHaveText("2 blocks");

  await page.keyboard.press("Space");
  await expect(jr(page)).toHaveAttribute("data-phase", "recording");
  await expect(part(page, "script").locator("h2")).toHaveText("S1 — Hook");
  await expect(part(page, "progress")).toHaveText("S1 of 2 · target 0:20");
  await expect(part(page, "status")).toContainText("Recording.");
  await page.keyboard.press("ArrowRight");
  await expect(part(page, "script").locator("h2")).toHaveText("S2 — Result");
  await page.keyboard.press("Space"); // pause: the English editor
  await expect(jr(page)).toHaveAttribute("data-phase", "editing");
  await expect(part(page, "status")).toContainText("Paused · editing. Esc leaves the edit.");
  await expect(jr(page).locator("textarea.rehearsal-editor")).toHaveAttribute("lang", "en");
  await page.keyboard.press("Escape");
  await expect(part(page, "status")).toContainText("Paused. Space to resume.");
  await part(page, "finish").click();

  await expect(page).toHaveURL(/#jurix-rehearsal-report=pitch-1:5$/);
  const reportEl = part(page, "report");
  await expect(reportEl).toContainText("pace 110 wpm, target 120");
  await expect(reportEl).toContainText("0:28 of 1:00 (−0:32)");
  await expect(reportEl).toContainText("phonation 80%");
  await expect(reportEl).toContainText("Fillers: um ×2");
  await expect(reportEl).toContainText("Estimated count.");
  await expect(reportEl.locator("h3").first()).toHaveText("Checkpoints");
  await expect(reportEl).toContainText("skipped");
  await expect(reportEl.locator(".coverage-completa")).toHaveText("complete");
  await expect(reportEl.locator(".coverage-omitida")).toHaveText("omitted");
  await expect(reportEl).toContainText("What you said");
  await expect(reportEl.locator(".rehearsal-play")).toHaveText("▶ Play the take");
  const text = await reportEl.innerText();
  expect(text).not.toMatch(/pulado|Parecer|ritmo|Antes do ensaio|completa|omitida/);

  expect(seen.segments).toEqual([
    { base: "jurix/rehearsal/pitch-1", slide_n: 1, part: 1 },
    { base: "jurix/rehearsal/pitch-1", slide_n: 2, part: 1 },
  ]);
  expect(seen.calls).toContain("POST /api/jurix/rehearsal/pitch-1/sessions/5/finish");
  expect(seen.calls.some((c) => c.includes(" /api/rehearsal/"))).toBe(false); // never the defence's routes
});

test("the JURIX report and script review hashes stay under JURIX", async ({ page }) => {
  await mock(page);
  await page.goto("/#jurix-rehearsal-report=pitch-1:5");
  await expect(part(page, "report")).toContainText("pace 110 wpm");
  await part(page, "review").click();
  await expect(page).toHaveURL(/#jurix-rehearsal-script=pitch-1$/);
  const rows = jr(page).locator(".script-row");
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toContainText("7 words");
  await expect(jr(page).locator(".script-thumb-none").first()).toHaveText("S1"); // no deck
  await expect(jr(page).locator(".script-review-summary")).toContainText("Pitch, 1 min · 2 blocks · 1:00");
  await jr(page).locator(".script-review-summary a", { hasText: "← Timed rehearsal" }).click();
  await expect(page).toHaveURL(/#jurix-rehearsal=pitch-1$/);
  await expect(part(page, "start")).toBeVisible();
});

test("lint errors (409) show a clear message in place of the rehearsal", async ({ page }) => {
  const seen = await mock(page);
  seen.unavailable = { status: 409, detail: "The JURIX content has lint errors; fix them first." };
  await page.goto("/#jurix-rehearsal=talk");
  await expect(page.locator(".jurix-rehearsal-unavailable")).toContainText("needs lint-clean content");
  await expect(page.locator("#jurix .jurix-rehearsal")).toHaveCount(0);
  await expect(page.locator("#jurix-status")).toHaveText("");
});

test("unconfigured JURIX (404) says how to configure it", async ({ page }) => {
  const seen = await mock(page);
  seen.unavailable = { status: 404, detail: "JURIX content is not configured (LOQUOR_JURIX_DIR)." };
  await page.goto("/#jurix-rehearsal-script=pitch-1");
  await expect(page.locator(".jurix-rehearsal-unavailable")).toContainText("Set LOQUOR_JURIX_DIR");
});

test("switching script mid-take asks first; leaving discards the take", async ({ page }) => {
  const seen = await mock(page);
  await openJurixReady(page);
  await page.keyboard.press("Space");
  await expect(jr(page)).toHaveAttribute("data-phase", "recording");

  page.once("dialog", (dialog) => void dialog.dismiss());
  await page.evaluate(() => (location.hash = "#jurix-rehearsal=talk"));
  await expect(page).toHaveURL(/#jurix-rehearsal=pitch-1$/);
  await expect(jr(page)).toHaveAttribute("data-phase", "recording");

  page.once("dialog", (dialog) => void dialog.accept());
  await page.evaluate(() => (location.hash = "#jurix-rehearsal=talk"));
  await expect(page.locator("#jurix-body .jurix-listhead h2")).toHaveText("Timed rehearsal — Talk");
  await expect.poll(() => seen.calls).toContain("POST /api/jurix/rehearsal/pitch-1/sessions/5/abandon");
  await expect(page.locator("#jurix .jurix-rehearsal")).toHaveCount(1); // only the one on screen
  await expect(part(page, "start")).toBeEnabled();
});

test("the defence rehearsal keeps its Portuguese after a JURIX run-through in the same page", async ({ page }) => {
  await mock(page);
  await openJurixReady(page);
  await page.evaluate(() => (location.hash = "#rehearsal"));
  await expect(page.locator("#jurix")).toBeHidden();
  await expect(page.locator("#rehearsal-start")).toHaveText("Começar");
  await expect(page.locator("#rehearsal-status")).toContainText("Microfone pronto. Espaço para começar.");
  await expect(page.locator("#rehearsal-sessions")).toHaveText("Nenhum ensaio ainda.");
  await expect(page.locator("#rehearsal-summary")).toHaveText("1 slides · ⏱ 0:30 · 0 checkpoints");
  await page.keyboard.press("Space");
  await expect(page.locator("#rehearsal")).toHaveAttribute("data-phase", "recording");
  await expect(page.locator("#rehearsal-progress")).toHaveText("S1 de 1 · alvo 0:30");
  await page.keyboard.press("ArrowRight");
  await expect(page).toHaveURL(/#rehearsal-report=9$/);
  const reportEl = page.locator("#rehearsal-report");
  await expect(reportEl).toContainText("ritmo 110 ppm, alvo 120");
  await expect(reportEl).toContainText("fonação 80 %");
  await expect(reportEl.locator(".coverage-completa")).toHaveText("completa");
  await expect(reportEl).toContainText("Parecer");
  await expect(reportEl).toContainText("Antes do ensaio");
  await expect(reportEl).not.toContainText("pace");
});
