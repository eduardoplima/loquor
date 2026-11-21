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
  const edited = n === 2; // slide 2 was edited once in the take, 1:01 in
  return {
    title,
    transcript: skipped ? null : "bom dia a todos",
    text_before: script.slides[n - 1].text,
    text_after: edited ? `${script.slides[n - 1].text} Mais uma frase.` : script.slides[n - 1].text,
    edited,
    edits: edited ? [{ id: 1, part: 1, elapsed_ms: 61000, created_at: "2026-11-09T10:01:01" }] : [],
    analysis_status: "done",
    segments: [{ id: n, part: 1, analysis_status: "done", duration_ms: 4000 }], // a skipped slide was still recorded
    timeline: skipped ? [] : [{ kind: "speech", start_ms: 0, end_ms: 4000 }],
    metrics: {
      n, target_s: 30, actual_s: skipped ? 0 : 28, delta_s: skipped ? -30 : -2,
      words_scripted: 7, words_spoken: skipped ? 0 : 7,
      wpm_total: skipped ? null : 110, wpm_speaking: skipped ? null : 125,
      spoken_ratio: skipped ? null : 0.9, phonation_ratio: skipped ? null : 0.8,
      articulation_nuclei_per_s: skipped ? null : 4,
      speech_rate_nuclei_per_s: skipped ? null : 3.5, mean_run_nuclei: skipped ? null : 6,
      runs: skipped ? 0 : 2, nuclei: skipped ? 0 : 12, pauses, long_pauses: [],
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
  slides_edited: 1,
  slides: [slideReport(1, "Abertura", false), slideReport(2, "Método", true), slideReport(3, "Conclusão", false)],
  checkpoints: [{ slide_n: 2, planned_s: 30, actual_s: 28, delta_s: -2 }],
  totals: {
    target_s: 75, actual_s: 56, delta_s: -19, words_scripted: 15, words_spoken: 11,
    wpm_total: 110, phonation_ratio: 0.8, speech_rate_nuclei_per_s: 3.5, mean_run_nuclei: 6, runs: 4, pauses,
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

/** 16 kHz mono 16-bit silence. Ten seconds, so a take is still playing when the report
 * re-renders and the pause click meets a playing player, never one that already ended. */
function silentWav(seconds = 10): Buffer {
  const data = Math.round(16000 * seconds) * 2;
  const wav = Buffer.alloc(44 + data);
  wav.write("RIFF", 0, "ascii");
  wav.writeUInt32LE(36 + data, 4);
  wav.write("WAVEfmt ", 8, "ascii");
  wav.writeUInt32LE(16, 16); // fmt chunk size
  wav.writeUInt16LE(1, 20); // PCM
  wav.writeUInt16LE(1, 22); // mono
  wav.writeUInt32LE(16000, 24);
  wav.writeUInt32LE(16000 * 2, 28); // byte rate
  wav.writeUInt16LE(2, 32); // block align
  wav.writeUInt16LE(16, 34); // bits per sample
  wav.write("data", 36, "ascii");
  wav.writeUInt32LE(data, 40);
  return wav;
}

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

interface EditBody {
  slide_n: number;
  part: number;
  elapsed_ms: number;
  text: string;
}

interface Mock {
  segments: SegmentMeta[];
  edits: EditBody[];
  slideEdits: { slide_n: number; text: string }[];
  latest: Record<number, string>; // the server's text per slide after the review's saves
  calls: string[];
  starts: (number | null)[]; // the slide_n of each session started; null is a whole run
  feedbackAsked: number;
}

let busyTake = false; // a take records elsewhere: the review's saves get 409
test.beforeEach(() => {
  busyTake = false;
});

async function mock(page: Page): Promise<Mock> {
  const latest = Object.fromEntries(script.slides.map((s) => [s.n, s.text]));
  const seen: Mock = { segments: [], edits: [], slideEdits: [], latest, calls: [], starts: [], feedbackAsked: 0 };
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

    if (key === "GET /api/rehearsal/script")
      return json({ ...script, slides: script.slides.map((s) => ({ ...s, text: latest[s.n] })) });
    if (key === "GET /api/rehearsal/sessions") return json([]);
    if (key === "POST /api/rehearsal/sessions") {
      const body = (request.postDataJSON() ?? {}) as { slide_n?: number };
      seen.starts.push(body.slide_n ?? null);
      return json({ id: 9, slide_n: body.slide_n ?? null, script }, 201);
    }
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
    if (key === "POST /api/rehearsal/sessions/9/edits") {
      const body = request.postDataJSON() as EditBody;
      if (/^## /m.test(body.text))
        return json({ detail: "o texto não pode ter linha começando com '## ' nem uma linha '---'" }, 422);
      seen.edits.push(body);
      const words = body.text.split(/\s+/).filter(Boolean).length;
      return json({ edit_id: seen.edits.length, slide_n: body.slide_n, text: body.text, word_count: words }, 201);
    }
    const put = key.match(/^PUT \/api\/rehearsal\/script\/slides\/(\d+)$/);
    if (put) {
      const slide_n = Number(put[1]);
      const body = request.postDataJSON() as { text: string };
      if (busyTake) return json({ detail: "Há um ensaio em andamento." }, 409);
      if (/^## /m.test(body.text))
        return json(
          { detail: "Texto inválido: o texto não pode ter linha começando com '## ' nem uma linha '---'." },
          422,
        );
      if (body.text === latest[slide_n]) return json({ detail: "texto igual ao atual" }, 409);
      latest[slide_n] = body.text;
      seen.slideEdits.push({ slide_n, text: body.text });
      const words = body.text.split(/\s+/).filter(Boolean).length;
      return json({ edit_id: 100 + seen.slideEdits.length, slide_n, text: body.text, word_count: words });
    }
    if (key === "GET /api/rehearsal/script/download")
      return route.fulfill({ status: 200, contentType: "text/markdown", body: "# x" });
    if (key === "POST /api/rehearsal/sessions/9/finish") return json({ ok: true });
    if (key === "POST /api/rehearsal/sessions/9/abandon") return json({ ok: true });
    if (key === "POST /api/rehearsal/sessions/9/feedback/retry") {
      seen.feedbackAsked += 1;
      return json({ id: 9, feedback_status: "pending" });
    }
    if (key === "GET /api/rehearsal/sessions/9/report") {
      const only = seen.starts[seen.starts.length - 1] ?? null;
      if (only === null) return json(report);
      return json({
        ...report,
        slide_n: only,
        slides: report.slides.filter((s) => s.metrics.n === only),
        checkpoints: [],
        feedback_status: seen.feedbackAsked ? "done" : "none",
        feedback: seen.feedbackAsked ? report.feedback : null,
      });
    }
    if (/^GET \/api\/rehearsal\/sessions\/9\/segments\/\d+\/audio$/.test(key))
      return route.fulfill({ status: 200, contentType: "audio/wav", body: silentWav() });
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
  await expect(page.locator("#rehearsal-script-pane h2")).toHaveText("S1 — Abertura");

  await page.keyboard.press("Space");
  await expect(page.locator("#rehearsal")).toHaveAttribute("data-phase", "recording");
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#rehearsal-script-pane h2")).toHaveText("S2 — Método");
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#rehearsal-script-pane h2")).toHaveText("S3 — Conclusão");
  await page.keyboard.press("Space"); // pausing opens the slide's editor
  await expect(page.locator("#rehearsal")).toHaveAttribute("data-phase", "editing");
  await page.keyboard.press("Escape"); // unchanged: nothing is sent
  await expect(page.locator("#rehearsal")).toHaveAttribute("data-phase", "paused");
  await page.keyboard.press("Space");
  await expect(page.locator("#rehearsal")).toHaveAttribute("data-phase", "recording");
  await page.keyboard.press("ArrowRight"); // next on the last slide finishes

  await expect(page).toHaveURL(/#rehearsal-report=9$/);
  const reportEl = page.locator("#rehearsal-report");
  await expect(reportEl).toContainText("pulado");
  // One skipped slide: its row says so, and so does its "O que você disse" cell.
  await expect(reportEl.locator("table.slides tr.texts").filter({ hasText: "pulado" })).toHaveCount(1);
  expect((await reportEl.innerText()).match(/pulado/g)).toHaveLength(2);
  await expect(reportEl.locator(".coverage-completa")).toBeVisible();

  expect(seen.segments.map(({ slide_n, part }) => ({ slide_n, part }))).toEqual([
    { slide_n: 1, part: 1 },
    { slide_n: 2, part: 1 },
    { slide_n: 3, part: 1 },
    { slide_n: 3, part: 2 },
  ]);
  expect(seen.calls).toContain("POST /api/rehearsal/sessions/9/finish");
  expect(seen.calls).not.toContain("POST /api/rehearsal/sessions/9/edits");
});

test("a single-slide take: pick the slide, record it, repeat it, ask for feedback", async ({ page }) => {
  const seen = await mock(page);
  await openReady(page);
  await page.locator("#rehearsal-slide-pick").selectOption("3");
  await expect(page.locator("#rehearsal-script-pane h2")).toHaveText("S3 — Conclusão");

  await page.keyboard.press("Space"); // the picker gave the focus back: Space starts
  await expect(page.locator("#rehearsal")).toHaveAttribute("data-phase", "recording");
  await expect(page.locator("#rehearsal-script-pane h2")).toHaveText("S3 — Conclusão");
  await expect(page.locator("#rehearsal-progress")).toContainText("S3");
  await page.keyboard.press("ArrowRight"); // next on a single slide finishes the take

  await expect(page).toHaveURL(/#rehearsal-report=9$/);
  const reportEl = page.locator("#rehearsal-report");
  await expect(reportEl.locator(".rehearsal-slide-take")).toContainText("Ensaio só do S3");
  await expect(reportEl.locator("table.slides tbody tr:not(.texts)")).toHaveCount(1);
  await expect(reportEl.locator("table.checkpoints")).toHaveCount(0);
  expect(seen.starts).toEqual([3]);
  expect(seen.segments.map(({ slide_n, part }) => ({ slide_n, part }))).toEqual([{ slide_n: 3, part: 1 }]);

  // feedback only when asked
  await expect(reportEl).toContainText("o parecer só vem quando pedido");
  expect(seen.feedbackAsked).toBe(0);
  await reportEl.locator("#rehearsal-feedback-retry").click();
  await expect(reportEl.locator(".coverage-completa")).toBeVisible();
  expect(seen.feedbackAsked).toBe(1);

  // record again: straight into a new take of the same slide
  await reportEl.locator(".rehearsal-record-again").click();
  await expect(page).toHaveURL(/#rehearsal$/);
  await expect(page.locator("#rehearsal")).toHaveAttribute("data-phase", "recording");
  await expect(page.locator("#rehearsal-script-pane h2")).toHaveText("S3 — Conclusão");
  expect(seen.starts).toEqual([3, 3]);
});

test("the picker left on the whole script starts a whole run", async ({ page }) => {
  const seen = await mock(page);
  await openReady(page);
  await expect(page.locator("#rehearsal-slide-pick")).toHaveValue("");
  await expect(page.locator("#rehearsal-slide-pick option")).toHaveCount(4);
  await page.keyboard.press("Space");
  await expect(page.locator("#rehearsal")).toHaveAttribute("data-phase", "recording");
  await expect(page.locator("#rehearsal-script-pane h2")).toHaveText("S1 — Abertura");
  expect(seen.starts).toEqual([null]);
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
  await expect(page.locator("#rehearsal-script-pane h2")).toContainText("S1");
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#rehearsal-script-pane h2")).toContainText("S2");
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
    segments: [{ id: 41, part: 1, analysis_status: "failed", duration_ms: 4000 }],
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

const phase = (page: Page) => expect(page.locator("#rehearsal"));
const editor = (page: Page) => page.locator("#rehearsal-editor");

/** Start the take and pause on S1: the editor opens, focused, with S1's text. */
async function pauseIntoEditor(page: Page): Promise<void> {
  await page.keyboard.press("Space");
  await phase(page).toHaveAttribute("data-phase", "recording");
  await page.keyboard.press("Space");
  await phase(page).toHaveAttribute("data-phase", "editing");
  await expect(editor(page)).toBeFocused();
}

test("pause, edit the slide text, resume, finish: the edit is sent and the report shows it", async ({ page }) => {
  const seen = await mock(page);
  await openReady(page);
  await page.keyboard.press("Space");
  await phase(page).toHaveAttribute("data-phase", "recording");
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#rehearsal-script-pane h2")).toHaveText("S2 — Método");

  await page.keyboard.press("Space");
  await phase(page).toHaveAttribute("data-phase", "editing");
  await expect(editor(page)).toBeFocused();
  await expect(editor(page)).toHaveValue("Usei um método simples.");
  await expect(page.locator("#rehearsal-status")).toContainText("Pausado · editando. Esc sai da edição.");
  await page.keyboard.type(" Mais uma frase.");
  await page.keyboard.press("Escape");
  await phase(page).toHaveAttribute("data-phase", "paused");
  await expect(editor(page)).toBeVisible();

  await page.keyboard.press("Space");
  await phase(page).toHaveAttribute("data-phase", "recording");
  await expect(editor(page)).toHaveCount(0);
  await expect(page.locator("#rehearsal-script-pane")).toContainText("Usei um método simples. Mais uma frase.");
  await page.keyboard.press("ArrowRight");
  await expect(page.locator("#rehearsal-script-pane h2")).toHaveText("S3 — Conclusão");
  await page.keyboard.press("ArrowRight");

  await expect(page).toHaveURL(/#rehearsal-report=9$/);
  expect(seen.edits.map(({ slide_n, part, text }) => ({ slide_n, part, text }))).toEqual([
    { slide_n: 2, part: 1, text: "Usei um método simples. Mais uma frase." },
  ]);
  expect(seen.edits[0].elapsed_ms).toBeGreaterThanOrEqual(0);
  const editAt = seen.calls.indexOf("POST /api/rehearsal/sessions/9/edits");
  const segmentPosts = seen.calls
    .map((call, i) => (call === "POST /api/rehearsal/sessions/9/segments" ? i : -1))
    .filter((i) => i >= 0);
  const s2Part1 = segmentPosts[seen.segments.findIndex((s) => s.slide_n === 2 && s.part === 1)];
  expect(editAt).toBeGreaterThan(s2Part1);
  expect(editAt).toBeLessThan(seen.calls.indexOf("POST /api/rehearsal/sessions/9/finish"));

  const reportEl = page.locator("#rehearsal-report");
  await expect(reportEl.locator(".texts-grid")).toHaveCount(3);
  await expect(reportEl.locator(".texts-grid").first()).toContainText("Antes do ensaio");
  await expect(reportEl.locator(".texts-grid").first()).toContainText("Roteiro final");
  await expect(reportEl.locator(".texts-grid").first()).toContainText("O que você disse");
  await expect(reportEl).toContainText("1 slide editado nesta tomada");
  await expect(reportEl.locator(".edited-note")).toHaveText("Editado 1× (aos 1:01, parte 1)");
  await expect(reportEl.locator('a[download][href$="/api/rehearsal/script/download"]')).toHaveCount(1);
});

test("a blank edit is not saved and the previous text stays", async ({ page }) => {
  const seen = await mock(page);
  await openReady(page);
  await pauseIntoEditor(page);
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.press("Backspace");
  await expect(editor(page)).toHaveValue("");
  await page.keyboard.press("Escape");
  await phase(page).toHaveAttribute("data-phase", "paused");
  await expect(page.locator("#rehearsal-status")).toContainText("Texto vazio: edição não salva.");
  await expect(editor(page)).toHaveValue("Bom dia a todos.\n\nVou começar agora.");
  await page.keyboard.press("Space");
  await phase(page).toHaveAttribute("data-phase", "recording");
  await expect(page.locator("#rehearsal-script-pane")).toContainText("Vou começar agora.");
  await page.keyboard.press("Escape");
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(/#rehearsal-report=9$/);
  expect(seen.edits).toEqual([]);
  expect(seen.calls).not.toContain("POST /api/rehearsal/sessions/9/edits");
});

test("a text with a block-breaking line is refused and the editor stays open", async ({ page }) => {
  const seen = await mock(page);
  await openReady(page);
  await pauseIntoEditor(page);
  await page.keyboard.type("\n## S9");
  await page.keyboard.press("Escape");
  await expect(page.locator("#rehearsal-status")).toContainText("## ");
  await phase(page).toHaveAttribute("data-phase", "editing");
  await expect(editor(page)).toBeVisible();
  await expect(editor(page)).toBeFocused();

  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.type("Texto novo.");
  await page.keyboard.press("Escape");
  await phase(page).toHaveAttribute("data-phase", "paused");
  await page.locator("#rehearsal-finish").click();
  await expect(page).toHaveURL(/#rehearsal-report=9$/);
  expect(seen.edits.map(({ slide_n, part, text }) => ({ slide_n, part, text }))).toEqual([
    { slide_n: 1, part: 1, text: "Texto novo." },
  ]);
});

test("pausing the same slide twice edits the latest text with part 2", async ({ page }) => {
  const seen = await mock(page);
  await openReady(page);
  await pauseIntoEditor(page);
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.type("Primeiro.");
  await page.keyboard.press("Escape");
  await phase(page).toHaveAttribute("data-phase", "paused");
  await page.keyboard.press("Space");
  await phase(page).toHaveAttribute("data-phase", "recording");
  await page.keyboard.press("Space");
  await phase(page).toHaveAttribute("data-phase", "editing");
  await expect(editor(page)).toHaveValue("Primeiro.");
  await page.keyboard.type(" Segundo.");
  await page.keyboard.press("Escape");
  await phase(page).toHaveAttribute("data-phase", "paused");
  await page.keyboard.press("Space");
  await phase(page).toHaveAttribute("data-phase", "recording");
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");

  await expect(page).toHaveURL(/#rehearsal-report=9$/);
  expect(seen.edits.map(({ slide_n, part, text }) => ({ slide_n, part, text }))).toEqual([
    { slide_n: 1, part: 1, text: "Primeiro." },
    { slide_n: 1, part: 2, text: "Primeiro. Segundo." },
  ]);
  for (const e of seen.edits) expect(e.elapsed_ms).toBeGreaterThanOrEqual(0);
});

test("a whitespace-only change is not an edit and never fails the take", async ({ page }) => {
  const seen = await mock(page);
  await openReady(page);
  const status = page.locator("#rehearsal-status");
  let failed = false;
  const watch = setInterval(() => {
    void status.textContent().then((t) => {
      if (t?.includes("falhou")) failed = true;
    }, () => undefined);
  }, 50);
  try {
    await page.keyboard.press("Space");
    await phase(page).toHaveAttribute("data-phase", "recording");
    await page.keyboard.press("ArrowRight");
    await expect(page.locator("#rehearsal-script-pane h2")).toHaveText("S2 — Método");
    await page.keyboard.press("Space");
    await phase(page).toHaveAttribute("data-phase", "editing");
    await expect(editor(page)).toBeFocused();
    await page.keyboard.press("End");
    await page.keyboard.press("Enter"); // a trailing newline: the server would store the same text
    await expect(editor(page)).toHaveValue("Usei um método simples.\n");
    await page.keyboard.press("Escape");
    await phase(page).toHaveAttribute("data-phase", "paused");
    await page.keyboard.press("Space");
    await phase(page).toHaveAttribute("data-phase", "recording");
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowRight");
    await expect(page).toHaveURL(/#rehearsal-report=9$/);
    await expect(page.locator("#rehearsal-report .texts-grid")).toHaveCount(3);
  } finally {
    clearInterval(watch);
  }
  expect(failed).toBe(false);
  expect(seen.edits).toEqual([]);
  expect(seen.calls).not.toContain("POST /api/rehearsal/sessions/9/edits");
});

test("a held Space that paused types nothing into the editor", async ({ page }) => {
  const seen = await mock(page);
  await openReady(page);
  await page.keyboard.press("Space");
  await phase(page).toHaveAttribute("data-phase", "recording");
  await page.keyboard.down("Space"); // pauses, the editor opens focused
  await phase(page).toHaveAttribute("data-phase", "editing");
  await expect(editor(page)).toBeFocused();
  for (let i = 0; i < 3; i++) await page.keyboard.down("Space"); // auto-repeat: `repeat` is true
  await page.keyboard.up("Space");
  await page.keyboard.press("Escape");
  await phase(page).toHaveAttribute("data-phase", "paused");
  await expect(editor(page)).toHaveValue("Bom dia a todos.\n\nVou começar agora.");
  expect(seen.edits).toEqual([]);
});

test("Esc inside the textarea never counts toward finishing", async ({ page }) => {
  const seen = await mock(page);
  await openReady(page);
  await pauseIntoEditor(page);
  await page.keyboard.press("Escape"); // inside the textarea: leaves the edit only
  await phase(page).toHaveAttribute("data-phase", "paused");
  await page.keyboard.press("Escape"); // on the window: arms the finish guard
  await expect(page.locator("#rehearsal-status")).toContainText("Esc de novo");
  await page.waitForTimeout(2500); // the guard lapses
  await page.keyboard.press("Escape"); // arms again, does not finish
  await expect(page.locator("#rehearsal-status")).toContainText("Esc de novo");
  await phase(page).toHaveAttribute("data-phase", "paused");
  expect(seen.calls).not.toContain("POST /api/rehearsal/sessions/9/finish");
});

async function deckTitle(page: Page): Promise<string | undefined> {
  const frame = page.frames().find((f) => f.url().includes("/rehearsal-deck/"));
  return frame?.evaluate(() => document.title);
}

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
  // Unchanged text after a reload: nothing is sent.
  await rows.nth(0).locator("textarea").fill(`  ${script.slides[0].text}  `);
  await rows.nth(0).locator("textarea").blur();
  // A later save lands only after anything those two blurs might have sent.
  const last = rows.nth(2).locator("textarea.script-text");
  await last.fill("Obrigado a todos.");
  await last.blur();
  await expect.poll(() => seen.slideEdits.length).toBe(3);
  expect(seen.slideEdits.at(-1)).toEqual({ slide_n: 3, text: "Obrigado a todos." });
  expect(seen.calls.filter((c) => c.startsWith("PUT")).length).toBe(3);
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

test("review page: a text the server already holds counts as saved", async ({ page }) => {
  const seen = await mock(page);
  await page.goto("/#rehearsal-script");
  const row = page.locator(".script-row").nth(1);
  const field = row.locator("textarea.script-text");
  await expect(field).toHaveValue("Usei um método simples.");
  seen.latest[2] = "Salvo em outra aba."; // the server moved on since this page loaded
  await field.fill("Salvo em outra aba.");
  await field.blur();
  await expect(row.locator(".script-saved")).toHaveText(/✓ salvo \d\d:\d\d/);
  await expect(field).toHaveValue("Salvo em outra aba.");
  await expect(field).toBeEnabled();
  await expect(row.locator(".script-words")).toHaveText("4");
  expect(seen.slideEdits).toEqual([]);
  expect(seen.calls).toContain("PUT /api/rehearsal/script/slides/2");
});

test("review page: the setup link leads there and the take is untouched", async ({ page }) => {
  await mock(page);
  await openReady(page);
  await page.locator("#rehearsal-review").click();
  await expect(page).toHaveURL(/#rehearsal-script$/);
  await expect(page.locator("#rehearsal-script-review")).toBeVisible();
  await expect(page.locator("#rehearsal-setup")).toBeHidden();
  const first = page.locator(".script-row").nth(0);
  await first.locator("textarea.script-text").fill("Bom dia, banca.");
  await first.locator("textarea.script-text").blur();
  await expect(first.locator(".script-saved")).toHaveText(/✓ salvo/);
  await page.goBack();
  await expect(page.locator("#rehearsal-start")).toBeEnabled();
  await expect(page.locator("#rehearsal-script-pane")).toContainText("Bom dia, banca.");
  await expect(page.locator("#rehearsal-script-pane")).not.toContainText("Vou começar agora.");
});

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
  await player.locator("audio").evaluate((a) => ((a as HTMLAudioElement & { kept?: boolean }).kept = true));
  await expect.poll(() => polls).toBeGreaterThanOrEqual(2); // the report re-rendered once meanwhile
  await expect(player.locator("audio")).toHaveAttribute("src", /\/segments\/3\/audio$/); // same element, same position
  expect(await player.locator("audio").evaluate((a) => (a as HTMLAudioElement & { kept?: boolean }).kept)).toBe(true);
  await expect(page.locator("#rehearsal-report .rehearsal-play")).toHaveText("⏸ Pausar"); // still playing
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

test("the player skips a segment that fails to load, says so, and chains on ended", async ({ page }) => {
  await mock(page);
  await page.route("**/api/rehearsal/sessions/9/segments/1/audio", (route) =>
    route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "sem áudio" }) }),
  );
  // A short S2, so it ends on its own (the mocked route serves no ranges, so no seeking).
  await page.route("**/api/rehearsal/sessions/9/segments/2/audio", (route) =>
    route.fulfill({ status: 200, contentType: "audio/wav", body: silentWav(1.5) }),
  );
  await page.goto("/#rehearsal-report=9");
  const player = page.locator("#rehearsal-report .rehearsal-player");
  const audio = player.locator("audio");
  await page.locator("#rehearsal-report .rehearsal-play").click();
  await expect(audio).toHaveAttribute("src", /\/segments\/2\/audio$/);
  await expect(player.locator(".rehearsal-player-label")).toContainText("Falha ao carregar o áudio do S1.");
  await expect(player.locator(".rehearsal-player-label")).toContainText("Tocando S2 — Método");
  // The notice stays while S2 plays, past its first timeupdates.
  await expect.poll(() => audio.evaluate((a) => (a as HTMLAudioElement).currentTime)).toBeGreaterThan(0.3);
  await expect(player.locator(".rehearsal-player-label")).toContainText("Falha ao carregar o áudio do S1.");
  // S2 ends: the player moves on to S3 and the notice goes.
  await expect(audio).toHaveAttribute("src", /\/segments\/3\/audio$/);
  await expect(player.locator(".rehearsal-player-label")).toContainText("Tocando S3 — Conclusão");
  await expect(player.locator(".rehearsal-player-label")).not.toContainText("Falha");
});
