import { expect, test, type Page } from "@playwright/test";

// The JURIX tab against a fully mocked API. What is under test is the overview and its
// progress, the drill card (listen, record, result), the error messages, the lint state and
// the leave-while-recording guard. The microphone is Chromium's fake device.

interface Item {
  id: string;
  kind: "term" | "number" | "sentence";
  source: string;
  block_n: number | null;
  block_title: string | null;
  category: string | null;
  note: string | null;
  display: string;
  spoken: string;
  attempts: number;
  last_score: number | null;
  best_score: number | null;
  last_attempt_id: number | null;
}

const base = {
  block_n: null, block_title: null, category: null, note: null, attempts: 0,
  last_score: null, best_score: null, last_attempt_id: null,
};
const initialItems = (): Item[] => [
  { ...base, id: "t1", kind: "term", source: "terms", category: "Models", display: "BERTimbau", spoken: "BERT im bow", note: "Stress on the first syllable.", attempts: 2, last_score: 70, best_score: 82, last_attempt_id: 5 },
  { ...base, id: "t2", kind: "term", source: "terms", category: "Models", display: "threshold", spoken: "threshold" },
  { ...base, id: "t3", kind: "term", source: "terms", category: "Metrics", display: "precision", spoken: "precision" },
  { ...base, id: "n1", kind: "number", source: "numbers", display: "0.871", spoken: "zero point eight seven one" },
  { ...base, id: "s1", kind: "sentence", source: "talk", block_n: 1, block_title: "Intro", display: "We label court decisions.", spoken: "We label court decisions." },
];

const script = { slug: "talk", title: "Talk", blocks: [{ n: 1, title: "Intro", target_s: 30 }] };
const lintErrors = [
  { kind: "token", file: "terms.tsv", item: "BERTimbau", tokens: ["bertimbau"], message: "not in the lexicon" },
];

const result = {
  model_version: "test-model",
  target_accent: "en-US",
  score_kind: "model_prediction",
  calibration: "experimental",
  transcript: "threshold",
  caveat: "Experimental estimates.",
  words: [
    {
      position: 0, word: "threshold", status: "experimental", reason: null, score: 77,
      start_ms: 0, end_ms: 700, playback_start_ms: 0, playback_end_ms: 800,
      phones: [{ phone: "TH", ipa: "θ", start_ms: 0, end_ms: 100, score: 64, error_probability: 0.3, gop: -1 }],
    },
  ],
};

function silentWav(seconds = 2): Buffer {
  const data = Math.round(16000 * seconds) * 2;
  const wav = Buffer.alloc(44 + data);
  wav.write("RIFF", 0, "ascii");
  wav.writeUInt32LE(36 + data, 4);
  wav.write("WAVEfmt ", 8, "ascii");
  wav.writeUInt32LE(16, 16);
  wav.writeUInt16LE(1, 20);
  wav.writeUInt16LE(1, 22);
  wav.writeUInt32LE(16000, 24);
  wav.writeUInt32LE(32000, 28);
  wav.writeUInt16LE(2, 32);
  wav.writeUInt16LE(16, 34);
  wav.write("data", 36, "ascii");
  wav.writeUInt32LE(data, 40);
  return wav;
}

interface Mock {
  calls: string[];
  attempts: { itemId: string; hasMeta: boolean }[];
  fail: { status: number; code: string; message: string; extra?: object } | null;
  lint: boolean;
}

async function mock(page: Page, opts: { lint?: boolean } = {}): Promise<Mock> {
  const items = initialItems();
  const seen: Mock = { calls: [], attempts: [], fail: null, lint: opts.lint ?? false };
  await page.route("**/api/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const key = `${request.method()} ${url.pathname}`;
    seen.calls.push(`${key}${url.search}`);
    const json = (data: unknown, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(data) });

    if (key === "GET /api/jurix/content") {
      if (url.searchParams.get("reload")) seen.lint = false;
      if (seen.lint) return json({ configured: true, lint_errors: lintErrors, items: [] });
      return json({ configured: true, lint_errors: [], scripts: [script], items });
    }
    if (key === "GET /api/jurix/weak-words")
      return json({
        words: [
          { word: "the", mean_score: 20, n: 9, item_ids: ["s1"] },
          { word: "threshold", mean_score: 41, n: 3, item_ids: ["s1", "t2"] },
          { word: "rare", mean_score: 30, n: 1, item_ids: ["t3"] },
        ],
      });
    const model = key.match(/^GET \/api\/jurix\/items\/(\w+)\/model$/);
    if (model) {
      if (model[1] === "n1")
        return json({ detail: { code: "tts_unavailable", message: "no engine" } }, 503);
      return route.fulfill({ status: 200, contentType: "audio/wav", body: silentWav() });
    }
    const attempt = key.match(/^POST \/api\/jurix\/items\/(\w+)\/attempts$/);
    if (attempt) {
      const body = request.postDataBuffer()?.toString("latin1") ?? "";
      seen.attempts.push({ itemId: attempt[1], hasMeta: /name="capture_meta"/.test(body) });
      if (seen.fail)
        return json({ detail: { code: seen.fail.code, message: seen.fail.message, ...seen.fail.extra } }, seen.fail.status);
      const item = items.find((i) => i.id === attempt[1])!;
      item.attempts += 1;
      item.last_score = 77;
      item.best_score = Math.max(item.best_score ?? 0, 77);
      item.last_attempt_id = 9;
      return json({
        attempt_id: 9, item_id: attempt[1], score: 77, duration_ms: 2000, result,
        capture_verification: { ok: true, problems: [] },
      }, 201);
    }
    if (key === "GET /api/jurix/attempts/9")
      return json({ attempt_id: 9, item_id: "t2", score: 77, duration_ms: 2000, result });
    if (key === "GET /api/jurix/attempts/9/audio/clip")
      return route.fulfill({ status: 200, contentType: "audio/wav", body: silentWav(1) });
    return json({ detail: `unmocked ${key}` }, 404);
  });
  return seen;
}

test("the overview lists each drill with progress and a filtered weak-words panel", async ({ page }) => {
  await mock(page);
  await page.goto("/#jurix");
  await expect(page.locator("#jurix-progress")).toHaveText("1 / 5 done · mean best 82");
  const lists = page.locator(".jurix-list");
  await expect(lists).toHaveCount(3);
  await expect(lists.nth(0)).toContainText("Terms");
  await expect(lists.nth(0)).toContainText("1 / 3 done · mean best 82");
  await expect(lists.nth(1)).toContainText("0 / 1 done");
  await expect(lists.nth(2)).toContainText("Sentences — Talk");
  // "the" is a function word and "rare" was seen once: only "threshold" is left.
  const words = page.locator(".jurix-weak-word");
  await expect(words).toHaveCount(1);
  await expect(words.first()).toContainText("threshold");
  await words.first().click();
  await expect(page).toHaveURL(/#jurix-terms$/);
  await expect(page.locator("#jurix-display")).toHaveText("threshold"); // the term, not the sentence
});

test("a term card: listen, record, score, and the item updates in place", async ({ page }) => {
  const seen = await mock(page);
  await page.goto("/#jurix-terms");
  await expect(page.locator("#jurix-display")).toHaveText("BERTimbau");
  await expect(page.locator("#jurix-spoken")).toHaveText("Said as: BERT im bow");
  await expect(page.locator("#jurix-item-note")).toHaveText("Stress on the first syllable.");
  await expect(page.locator("#jurix-attempts")).toContainText("2 attempts · last 70 · best 82");

  await page.locator("#jurix-next").click();
  await expect(page.locator("#jurix-display")).toHaveText("threshold");
  await expect(page.locator("#jurix-spoken")).toBeHidden(); // same as display
  await expect(page.locator("#jurix-attempts")).toHaveText("Not attempted yet.");

  await page.locator("#jurix-listen").click();
  await expect.poll(() => seen.calls.includes("GET /api/jurix/items/t2/model")).toBe(true);

  await page.locator("#jurix-record").click();
  await expect(page.locator("#jurix-record")).toHaveText("Stop");
  await page.waitForTimeout(400);
  await page.locator("#jurix-record").click();
  await expect(page.locator(".jurix-score")).toContainText("Score 77");
  expect(seen.attempts).toEqual([{ itemId: "t2", hasMeta: true }]);
  const word = page.locator("#jurix-result .pronunciation-word");
  await expect(word).toContainText("threshold");
  await expect(word).toContainText("/θ/");
  await expect(word.locator("[data-word-clip]")).toHaveAttribute(
    "data-word-clip",
    "/api/jurix/attempts/9/audio/clip?start_ms=0&end_ms=800",
  );
  await expect(page.locator("#jurix-attempts")).toHaveText("1 attempt · last 77 · best 77");
  await expect(page.locator("#jurix-progress")).toHaveText("2 / 3 done · mean best 80");
});

test("next weakest picks the unattempted item first", async ({ page }) => {
  await mock(page);
  await page.goto("/#jurix-terms");
  await expect(page.locator("#jurix-display")).toHaveText("BERTimbau");
  await page.locator("#jurix-weakest").click();
  await expect(page.locator("#jurix-display")).toHaveText("threshold");
});

test("a recording over 30 seconds shows a friendly message", async ({ page }) => {
  const seen = await mock(page);
  seen.fail = { status: 422, code: "too_long", message: "raw backend text" };
  await page.goto("/#jurix-terms");
  await expect(page.locator("#jurix-display")).toHaveText("BERTimbau");
  await page.locator("#jurix-record").click();
  await expect(page.locator("#jurix-record")).toHaveText("Stop");
  await page.locator("#jurix-record").click();
  await expect(page.locator("#jurix-status")).toContainText("longer than 30 seconds");
  await expect(page.locator("#jurix-record")).toHaveText("Record");
  await expect(page.locator("#jurix-result .pronunciation-word")).toHaveCount(0);
});

test("start over discards the take and records again without uploading", async ({ page }) => {
  const seen = await mock(page);
  await page.goto("/#jurix-terms");
  await expect(page.locator("#jurix-display")).toHaveText("BERTimbau");
  // always on screen, usable only during a take
  await expect(page.locator("#jurix-restart")).toBeVisible();
  await expect(page.locator("#jurix-restart")).toBeDisabled();
  await page.locator("#jurix-record").click();
  await expect(page.locator("#jurix-record")).toHaveText("Stop");
  await expect(page.locator("#jurix-restart")).toBeEnabled();

  await page.locator("#jurix-restart").click();
  await expect(page.locator("#jurix-status")).toContainText("Take discarded");
  await expect(page.locator("#jurix-record")).toHaveText("Stop");
  expect(seen.attempts).toEqual([]);

  await page.waitForTimeout(300);
  await page.locator("#jurix-record").click();
  await expect(page.locator(".jurix-score")).toContainText("Score");
  expect(seen.attempts).toHaveLength(1); // only the second take was sent
  await expect(page.locator("#jurix-restart")).toBeDisabled();
});

test("pause holds the take, resume continues it, and stop while paused scores it", async ({ page }) => {
  const seen = await mock(page);
  await page.goto("/#jurix-terms");
  await expect(page.locator("#jurix-display")).toHaveText("BERTimbau");
  const pause = page.locator("#jurix-pause");
  await expect(pause).toBeVisible();
  await expect(pause).toBeDisabled();
  await expect(pause).toHaveText("Pause");

  await page.locator("#jurix-record").click();
  await expect(pause).toBeEnabled();
  await pause.click();
  await expect(pause).toHaveText("Resume");
  await expect(page.locator("#jurix-status")).toContainText("Paused");
  await expect(page.locator("#jurix-record")).toHaveText("Stop");
  await expect(page.locator("#jurix-restart")).toBeEnabled();
  await expect(page.locator("#jurix-next")).toBeDisabled(); // still a take: no moving away
  expect(seen.attempts).toEqual([]);

  await pause.click();
  await expect(pause).toHaveText("Pause");
  await expect(page.locator("#jurix-status")).toContainText("Recording");
  await page.waitForTimeout(300);
  await pause.click();
  await page.locator("#jurix-record").click(); // stop while paused
  await expect(page.locator(".jurix-score")).toContainText("Score");
  expect(seen.attempts).toHaveLength(1);
  await expect(pause).toBeDisabled();
  await expect(pause).toHaveText("Pause");
});

test("start over from a pause records afresh", async ({ page }) => {
  const seen = await mock(page);
  await page.goto("/#jurix-terms");
  await page.locator("#jurix-record").click();
  await expect(page.locator("#jurix-pause")).toBeEnabled();
  await page.locator("#jurix-pause").click();
  await page.locator("#jurix-restart").click();
  await expect(page.locator("#jurix-status")).toContainText("Take discarded");
  await expect(page.locator("#jurix-pause")).toHaveText("Pause");
  await expect(page.locator("#jurix-record")).toHaveText("Stop");
  expect(seen.attempts).toEqual([]);
});

test("a missing model voice shows a friendly message", async ({ page }) => {
  await mock(page);
  await page.goto("/#jurix-numbers");
  await page.locator("#jurix-listen").click();
  await expect(page.locator("#jurix-status")).toContainText("model voice is not available");
});

test("lint errors replace the drills until the content is reloaded", async ({ page }) => {
  const seen = await mock(page, { lint: true });
  await page.goto("/#jurix-terms");
  await expect(page.locator(".jurix-lint")).toContainText("terms.tsv");
  await expect(page.locator(".jurix-lint")).toContainText("bertimbau");
  await expect(page.locator(".jurix-lint")).toContainText("not in the lexicon");
  await expect(page.locator("#jurix-record")).toHaveCount(0);
  await page.locator("#jurix-reload").click();
  await expect(page.locator("#jurix-display")).toHaveText("BERTimbau");
  expect(seen.calls).toContain("GET /api/jurix/content?reload=1");
});

test("leaving while recording asks first, and staying keeps the take", async ({ page }) => {
  await mock(page);
  await page.goto("/#jurix-terms");
  await page.locator("#jurix-record").click();
  await expect(page.locator("#jurix-record")).toHaveText("Stop");

  page.once("dialog", (dialog) => void dialog.dismiss());
  await page.evaluate(() => (location.hash = "#library"));
  await expect(page).toHaveURL(/#jurix-terms$/);
  await expect(page.locator("#jurix-record")).toHaveText("Stop");
  await expect(page.locator("#jurix")).toBeVisible();

  page.once("dialog", (dialog) => void dialog.accept());
  await page.evaluate(() => (location.hash = "#library"));
  await expect(page.locator("#jurix")).toBeHidden();
  await expect(page.locator("#library")).toBeVisible();
});

test("the rehearsal hash opens the script's timed rehearsal", async ({ page }) => {
  await mock(page);
  await page.goto("/#jurix-rehearsal=talk");
  await expect(page.locator("#jurix-body .jurix-listhead h2")).toHaveText("Timed rehearsal — Talk");
  await expect(page.locator("#jurix-body")).not.toContainText("coming in J3");
  // This file mocks no rehearsal route: the unmocked 404 is shown in place of the view.
  await expect(page.locator(".jurix-rehearsal-unavailable")).toContainText("no timed rehearsal");
});
