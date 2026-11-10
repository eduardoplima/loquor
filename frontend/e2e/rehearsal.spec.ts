import { expect, test, type Page } from "@playwright/test";

// The rehearsal view against a fully mocked API and a stub deck page. What is under test is
// the keyboard-driven take on screen, the per-part uploads, and the hand-off to the report.

const script = {
  title: "Ensaio de teste",
  slides: [
    { n: 1, title: "Abertura", target_s: 30, text: "Bom dia a todos.\n\nVou começar agora.", word_count: 7 },
    { n: 2, title: "Método", target_s: 5, text: "Usei um método simples.", word_count: 4 },
    { n: 3, title: "Conclusão", target_s: 40, text: "Obrigado pela atenção.", word_count: 4 },
  ],
  checkpoints: [{ slide_n: 2, at_s: 30 }],
  total_target_s: 75,
};

const pauses = { count: 1, total_ms: 600, mean_ms: 600, max_ms: 600, per_minute: 2, histogram: [] };

function slideReport(n: number, title: string, skipped: boolean) {
  return {
    title,
    transcript: skipped ? null : "bom dia a todos",
    analysis_status: "done",
    segments: [{ id: n, part: 1, analysis_status: "done" }], // a skipped slide was still recorded
    timeline: skipped ? [] : [{ kind: "speech", start_ms: 0, end_ms: 4000 }],
    metrics: {
      n, target_s: 30, actual_s: skipped ? 0 : 28, delta_s: skipped ? -30 : -2,
      words_scripted: 7, words_spoken: skipped ? 0 : 7,
      wpm_total: skipped ? null : 110, wpm_speaking: skipped ? null : 125,
      spoken_ratio: skipped ? null : 0.9, phonation_ratio: skipped ? null : 0.8,
      articulation_nuclei_per_s: skipped ? null : 4, pauses, long_pauses: [],
      leading_silence_ms: 0, trailing_silence_ms: 0, skipped, analysed: !skipped, recorded: true,
      speech_ms: skipped ? 0 : 4000, window_ms: skipped ? 0 : 4000,
    },
  };
}

const report = {
  session_id: 9,
  started_at: "2026-11-09T10:00:00",
  finished_at: "2026-11-09T10:02:00",
  status: "finished",
  threshold_ms: 250,
  analysis_pending: 0,
  slides: [slideReport(1, "Abertura", false), slideReport(2, "Método", true), slideReport(3, "Conclusão", false)],
  checkpoints: [{ slide_n: 2, planned_s: 30, actual_s: 28, delta_s: -2 }],
  totals: {
    target_s: 75, actual_s: 56, delta_s: -19, words_scripted: 15, words_spoken: 11,
    wpm_total: 110, phonation_ratio: 0.8, pauses,
    crutch_words: {}, crutch_caveat: "Contagem aproximada.",
  },
  feedback_status: "done",
  feedback: {
    overall: { strengths: ["clara"], issues: ["curta"], suggestions: ["detalhar"] },
    slides: [
      { n: 1, coverage: "completa", missed_points: [], digressions: [], note: "ok" },
      { n: 2, coverage: "omitida", missed_points: ["método"], digressions: [], note: "não abordado" },
      { n: 3, coverage: "parcial", missed_points: ["fim"], digressions: [], note: "ok" },
    ],
  },
  feedback_error: null,
  feedback_model: "sonnet",
};

// Echoes every reveal.js-style command it receives into document.title.
const deckHtml = `<!doctype html><html><head><title>deck</title></head><body><p>deck</p>
<script>
window.addEventListener("message", (e) => {
  try {
    const data = JSON.parse(e.data);
    if (data.method === "slide") document.title = "slide " + JSON.stringify(data.args);
  } catch {}
});
</script></body></html>`;

interface SegmentMeta {
  slide_n: number;
  part: number;
  client_started_ms: number | null;
  client_ended_ms: number | null;
}

interface Mock {
  segments: SegmentMeta[];
  calls: string[];
}

async function mock(page: Page): Promise<Mock> {
  const seen: Mock = { segments: [], calls: [] };
  await page.route("**/rehearsal-deck/**", (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: deckHtml }),
  );
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    const key = `${request.method()} ${path}`;
    seen.calls.push(key);
    const json = (data: unknown, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(data) });

    if (key === "GET /api/rehearsal/script") return json(script);
    if (key === "GET /api/rehearsal/sessions") return json([]);
    if (key === "POST /api/rehearsal/sessions") return json({ id: 9, script }, 201);
    if (key === "POST /api/rehearsal/sessions/9/segments") {
      const body = request.postDataBuffer()?.toString("latin1") ?? "";
      const meta = body.match(/name="segment_meta"\r\n\r\n(\{[^\r]*\})/);
      if (!meta) return json({ detail: "no segment_meta" }, 422);
      const parsed = JSON.parse(meta[1]) as SegmentMeta;
      seen.segments.push(parsed);
      return json({
        segment_id: seen.segments.length,
        slide_n: parsed.slide_n,
        part: parsed.part,
        duration_ms: 1000,
        capture_verification: { ok: true, problems: [] },
      });
    }
    if (key === "POST /api/rehearsal/sessions/9/finish") return json({ ok: true });
    if (key === "POST /api/rehearsal/sessions/9/abandon") return json({ ok: true });
    if (key === "GET /api/rehearsal/sessions/9/report") return json(report);
    return json({ detail: `unmocked ${key}` }, 404);
  });
  return seen;
}

async function openReady(page: Page): Promise<void> {
  await page.goto("/#rehearsal");
  await expect(page.locator("#rehearsal-start")).toBeEnabled();
  // The mic opens right after the script loads; keys before that would start without it.
  await expect(page.locator("#rehearsal-status")).toContainText("Microfone pronto");
}

test("the fake microphone guard: tests record the fake device, never the room", async ({ page }) => {
  await mock(page);
  await page.goto("/#rehearsal");
  const label = await page.evaluate(async () => {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const [track] = stream.getAudioTracks();
    track.stop();
    return track.label;
  });
  expect(label).toMatch(/^Fake /);
});

test("a full take: start, three slides, pause once, finish, report", async ({ page }) => {
  const seen = await mock(page);
  await openReady(page);
  await expect(page.locator("#rehearsal-script h2")).toHaveText("S1 — Abertura");

  await page.keyboard.press("Space");
  await expect(page.locator("#rehearsal")).toHaveAttribute("data-phase", "recording");
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#rehearsal-script h2")).toHaveText("S2 — Método");
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#rehearsal-script h2")).toHaveText("S3 — Conclusão");
  await page.keyboard.press("Space");
  await expect(page.locator("#rehearsal")).toHaveAttribute("data-phase", "paused");
  await page.keyboard.press("Space");
  await expect(page.locator("#rehearsal")).toHaveAttribute("data-phase", "recording");
  await page.keyboard.press("ArrowRight"); // next on the last slide finishes

  await expect(page).toHaveURL(/#rehearsal-report=9$/);
  const reportEl = page.locator("#rehearsal-report");
  await expect(reportEl).toContainText("pulado");
  expect((await reportEl.innerText()).match(/pulado/g)).toHaveLength(1);
  await expect(reportEl.locator(".coverage-completa")).toBeVisible();

  expect(seen.segments.map(({ slide_n, part }) => ({ slide_n, part }))).toEqual([
    { slide_n: 1, part: 1 },
    { slide_n: 2, part: 1 },
    { slide_n: 3, part: 1 },
    { slide_n: 3, part: 2 },
  ]);
  expect(seen.calls).toContain("POST /api/rehearsal/sessions/9/finish");
});

test("Esc twice finishes the take", async ({ page }) => {
  const seen = await mock(page);
  await openReady(page);
  await page.keyboard.press("Space");
  await expect(page.locator("#rehearsal")).toHaveAttribute("data-phase", "recording");
  await page.keyboard.press("Escape");
  await expect(page.locator("#rehearsal-status")).toContainText("Esc de novo");
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(/#rehearsal-report=9$/);
  expect(seen.segments.map((s) => s.slide_n)).toEqual([1]);
});

test("arrow keys after clicking the deck still advance", async ({ page }) => {
  await mock(page);
  await openReady(page);
  await expect(page.locator("#rehearsal-deck")).toBeVisible();
  await page.keyboard.press("Space");
  await expect(page.locator("#rehearsal")).toHaveAttribute("data-phase", "recording");
  const box = await page.locator("#rehearsal-deck").boundingBox();
  if (!box) throw new Error("deck has no box");
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await expect(page.locator("#rehearsal-script h2")).toContainText("S1");
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#rehearsal-script h2")).toContainText("S2");
});

test("the deck follows the slide", async ({ page }) => {
  await mock(page);
  await openReady(page);
  const frame = page.frameLocator("#rehearsal-deck");
  await expect(frame.locator("p")).toHaveText("deck"); // loaded
  await page.keyboard.press("Space");
  await expect(page.locator("#rehearsal")).toHaveAttribute("data-phase", "recording");
  await expect.poll(() => deckTitle(page)).toBe("slide [0,0]");
  await page.keyboard.press("ArrowRight");
  await expect.poll(() => deckTitle(page)).toBe("slide [1,0]");
});

test("Reprocessar queues a failed segment again and the report catches up", async ({ page }) => {
  const seen = await mock(page);
  let reanalyzed = false;
  const failedSlide = {
    ...slideReport(1, "Abertura", false),
    transcript: null,
    analysis_status: "failed",
    segments: [{ id: 41, part: 1, analysis_status: "failed" }],
  };
  await page.route("**/api/rehearsal/sessions/9/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    seen.calls.push(`${route.request().method()} ${path}`);
    const json = (data: unknown) =>
      route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(data) });
    if (path.endsWith("/segments/41/reanalyze")) {
      reanalyzed = true;
      return json({ segment_id: 41, analysis_status: "pending" });
    }
    if (path.endsWith("/report"))
      return json(reanalyzed ? report : { ...report, slides: [failedSlide, ...report.slides.slice(1)] });
    return route.fallback();
  });
  await page.goto("/#rehearsal-report=9");
  const button = page.locator('#rehearsal-report .rehearsal-reanalyze[data-segment="41"]');
  await expect(button).toHaveText("Reprocessar");
  await button.click();
  await expect(button).toHaveCount(0);
  await expect(page.locator("#rehearsal-report")).not.toContainText("sem transcrição");
  expect(seen.calls).toContain("POST /api/rehearsal/sessions/9/segments/41/reanalyze");
});

async function deckTitle(page: Page): Promise<string | undefined> {
  const frame = page.frames().find((f) => f.url().includes("/rehearsal-deck/"));
  return frame?.evaluate(() => document.title);
}
