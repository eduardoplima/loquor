import { test, expect, type Page } from "@playwright/test";

const passage = {
  id: 1,
  title: "The art of paying attention",
  body: "There is a certain pleasure in walking without a destination. The familiar streets become a little less familiar when we slow down enough to notice them. A window catches the morning light. Someone has planted flowers beside a doorway.\n\nWe do not always need to travel far to find something new. Sometimes, all it takes is a different pace.",
  difficulty: null,
};
const stats = {
  count: 1,
  total_ms: 300,
  mean_ms: 300,
  max_ms: 300,
  per_minute: 6,
  histogram: [{ lo_ms: 250, hi_ms: 500, count: 1 }],
};
const repair = {
  count: 0,
  per_minute: 0,
  confidence: "medium",
  caveat: "Estimated from transcription.",
};
async function mock(page: Page, empty = false, failUpload = false) {
  const texts = empty ? [] : [{ ...passage }];
  const sessions: object[] = [];
  let sessionBody: Record<string, unknown> = {};
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    const method = route.request().method();
    let data: unknown = [];
    if (path === "/api/texts") {
      if (method === "POST") {
        const t = { ...route.request().postDataJSON(), id: 2 };
        texts.push(t);
        data = { id: 2 };
      } else data = texts;
    } else if (path === "/api/prompts")
      data = [
        {
          id: 1,
          title: "A favourite place",
          body: "Describe a place where you feel at home.",
          difficulty: null,
        },
      ];
    else if (/\/api\/sessions\/\d+$/.test(path)) {
      data = {
        id: 1,
        mode: "read_aloud",
        pause_threshold_ms: 250,
        created_at: "2026-09-06T12:00:00Z",
        recording_id: 1,
        duration_ms: 10000,
      };
    } else if (path === "/api/sessions") {
      if (method === "POST") {
        sessionBody = route.request().postDataJSON();
        sessions.push({
          id: 1,
          ...sessionBody,
          pause_threshold_ms: 250,
          created_at: "2026-09-06T12:00:00Z",
        });
        data = { id: 1 };
      } else data = sessions;
    } else if (path.endsWith("/recordings")) {
      await new Promise((resolve) => setTimeout(resolve, 250));
      if (failUpload) {
        await route.fulfill({ status: 500, body: "Analysis unavailable" });
        return;
      }
      data = {
        id: 1,
        duration_ms: 10000,
        capture_verification: { ok: true, problems: [] },
      };
    } else if (path.endsWith("/analysis"))
      data = {
        recording_id: 1,
        mode: sessionBody.mode,
        threshold_ms: 250,
        duration_ms: 10000,
        phonation_time_ratio: 0.8,
        articulation_rate_acoustic: 2,
        syllable_nuclei_count: 20,
        pause_stats: stats,
        intervals: [],
      };
    else if (path.endsWith("/reading"))
      data = {
        recording_id: 1,
        reference: texts[0],
        words: [
          {
            position: 0,
            op: "match",
            ref_word: "There",
            spoken_word: "There",
            ref_index: 0,
            start_ms: 0,
            end_ms: 500,
            confidence: 0.9,
          },
          {
            position: 1,
            op: "skip",
            ref_word: "<img src=x onerror=alert(1)>",
            spoken_word: null,
            ref_index: 1,
            start_ms: null,
            end_ms: null,
            confidence: null,
          },
        ],
        summary: {
          accuracy: 0.95,
          hesitation_ms: 300,
          articulation_rate_acoustic: 2,
        },
      };
    else if (path.endsWith("/speaking"))
      data = {
        recording_id: 1,
        prompt: { title: "A favourite place" },
        transcript: "I enjoy the quiet.",
        words: [],
        metrics: {
          speech_rate: 2,
          articulation_rate_text: 2.5,
          articulation_rate_acoustic: 2,
          phonation_time_ratio: 0.8,
          mean_length_of_run: 4,
        },
        repair: {
          filled_pauses: repair,
          repetitions: repair,
          false_starts: repair,
        },
        breakdown: {
          caveat: "Heuristic boundaries.",
          mid_clause_pause_count: 1,
          end_clause_pause_count: 0,
          mid_clause_pause_rate_per_min: 6,
          end_clause_pause_rate_per_min: 0,
        },
        pause_locations: [],
        intervals: [],
        threshold_ms: 250,
        duration_ms: 10000,
        pause_stats: stats,
        syllable_fallback_rate: 0,
      };
    else if (path.includes("/trends/"))
      data = {
        mode: path.split("/").pop(),
        threshold_ms: 250,
        series: sessions.length
          ? path.endsWith("read_aloud")
            ? {
                accuracy: [
                  { recording_id: 1, created_at: "2026-09-06", value: 0.95 },
                ],
              }
            : {
                speech_rate: [
                  { recording_id: 1, created_at: "2026-09-06", value: 2 },
                ],
              }
          : {},
      };
    await route.fulfill({ json: data });
  });
  return () => sessionBody;
}

test("reading default, empty library, safe new text and reload default", async ({
  page,
}) => {
  await mock(page, true);
  await page.goto("/#drills");
  await expect(page.locator("#mode-reading")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page.locator("#record")).toBeDisabled();
  await expect(
    page.getByRole("link", { name: "Add your first text" }),
  ).toBeVisible();
  await page.locator("#text-title").fill("<b>My text</b>");
  await page.locator("#text-body").fill("My own passage.");
  await page.locator("#text-form button").click();
  await expect(page.locator("#passage-title")).toHaveText("<b>My text</b>");
  await expect(page.locator("#text-select")).toHaveValue("2");
  await expect(page.locator("#record")).toBeEnabled();
  await page.locator("#mode-speaking").click();
  await page.reload();
  await expect(page.locator("#mode-reading")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test("reading capture locks controls, renders safe results and refreshes trends", async ({
  page,
}) => {
  const payload = await mock(page);
  await page.goto("/#drills");
  await page.locator("#record").click();
  await expect(page.locator("#status")).toContainText("Recording…");
  await expect(page.locator("#mode-speaking")).toBeDisabled();
  await expect(page.locator("#text-select")).toBeDisabled();
  await page.waitForTimeout(1100);
  await expect(page.locator("#elapsed")).not.toHaveText("00:00");
  await page.locator("#record").click();
  await expect(page.locator("#record")).toBeDisabled();
  await expect(page.locator("#status")).toContainText("stored");
  expect(payload()).toMatchObject({ mode: "read_aloud", text_id: 1 });
  await expect(page.locator("#result .metric")).toHaveCount(3);
  await expect(page.locator("#result img")).toHaveCount(0);
  await expect(page.locator("#result .passage")).toContainText(
    "<img src=x onerror=alert(1)>",
  );
  await expect(page.locator("#trends")).toContainText("Accuracy");
  await page.locator("#trend-b").click();
  await expect(page.locator("#trends")).toContainText("Speech rate");
  await page.locator("#trend-a").click();
  await expect(page.locator("#trends")).not.toContainText("Speech rate");
  await page.evaluate(() => {
    HTMLMediaElement.prototype.play = async function () {
      document.body.dataset.playedAt = String(this.currentTime);
      this.dispatchEvent(new Event("timeupdate"));
    };
  });
  await page.locator("#karaoke").focus();
  await page.keyboard.press("Enter");
  await expect(page.locator(".w-active")).toHaveText("There");
  await page.locator("#result .w[data-start]").focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("body")).toHaveAttribute("data-played-at", "0");
});

test("spontaneous preparation cancellation and timed recording", async ({
  page,
}) => {
  await mock(page);
  await page.goto("/#drills");
  await page.locator("#mode-speaking").click();
  await page.locator("#record").click();
  await expect(page.locator("#status")).toContainText("Preparation");
  await page.locator("#record").click();
  await expect(page.locator("#status")).toContainText("cancelled");
  await page.locator("#prep-seconds").fill("0");
  await page.locator("#record-seconds").fill("5");
  await page.locator("#record").click();
  await expect(page.locator("#result .timeline")).toBeVisible({
    timeout: 12000,
  });
  await expect(page.locator("#result")).toContainText(
    "Estimated from transcription.",
  );
});

test("microphone denial releases controls", async ({ page }) => {
  await mock(page);
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      throw new DOMException("Denied", "NotAllowedError");
    };
  });
  await page.goto("/#drills");
  await page.locator("#record").click();
  await expect(page.locator("#status")).toContainText(
    "Microphone access was denied",
  );
  await expect(page.locator("#record")).toBeEnabled();
  await expect(page.locator("#mode-speaking")).toBeEnabled();
});

test("processing failure releases controls", async ({ page }) => {
  await mock(page, false, true);
  await page.goto("/#drills");
  await page.locator("#record").click();
  await expect(page.locator("#status")).toContainText("Recording…");
  await page.waitForTimeout(500);
  await page.locator("#record").click();
  await expect(page.locator("#status")).toContainText("Please try again");
  await expect(page.locator("#record")).toBeEnabled();
});

test("desktop and mobile layout", async ({ page }, testInfo) => {
  await mock(page);
  await page.setViewportSize({ width: 1440, height: 1100 });
  await page.goto("/#drills");
  await expect(page.locator("#reference")).toContainText(
    "There is a certain pleasure",
  );
  await page.screenshot({
    path: testInfo.outputPath("desktop.png"),
    fullPage: true,
  });
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: testInfo.outputPath("mobile.png"),
    fullPage: true,
  });
});

test("session rows open a dedicated session page", async ({ page }) => {
  await mock(page);
  await page.goto("/#drills");
  await page.evaluate(() =>
    fetch("/api/sessions", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ mode: "read_aloud" }),
    }),
  );
  await page.reload();
  await page.locator("#sessions tbody tr.session-row").first().click();
  await expect(page).toHaveURL(/#session=1$/);
  await expect(page.locator("#session-page")).toBeVisible();
  await expect(page.locator("#session-page-title")).toContainText("Session #1");
  await page.locator("#back-to-dashboard").click();
  await expect(page.locator("#practice")).toBeVisible();
});

test("saved French session follows the selected interface language", async ({ page }) => {
  await mock(page);
  await page.route("**/api/sessions/1", (route) => route.fulfill({ json: {
    id: 1, mode: "spontaneous", language: "fr", pause_threshold_ms: 250,
    created_at: "2026-09-06T12:00:00Z", recording_id: 1, duration_ms: 10000,
  } }));
  let scored = false;
  await page.route("**/api/recordings/1/pronunciation", (route) => {
    if (route.request().method() === "GET" && !scored)
      return route.fulfill({ status: 404, json: { detail: "not found" } });
    scored = true;
    return route.fulfill({ json: {
      model_version: "cnam-french/test", target_accent: "fr-FR",
      score_kind: "phoneme_similarity", calibration: "experimental",
      transcript: "ami", recognized_ipa: "ami", caveat: "Comparaison expérimentale.",
      words: [{ position: 0, word: "ami", score: 100, status: "experimental",
        reason: null, phones: [], playback_start_ms: 100, playback_end_ms: 600, expected_phones: ["a", "m", "i"], heard_phones: ["a", "m", "i"] }],
    } });
  });
  await page.goto("/#session=1");
  await expect(page.getByRole("button", { name: "Compare sounds" })).toBeVisible();
  await page.locator("#language-select").selectOption("fr");
  await page.getByRole("button", { name: "Comparer les sons" }).click();
  await expect(page.locator("#pronunciation-result")).toContainText("100% similarité");
  await expect(page.locator("#pronunciation-result")).toContainText("Reconnu : /a m i/");
  await expect(page.getByRole("button", { name: "Écouter le modèle" })).toBeEnabled();
  await expect(page.getByRole("button", { name: "Écouter ma voix" })).toHaveAttribute("data-word-clip", "/api/recordings/1/audio/clip?start_ms=100&end_ms=600");
  const model = await page.getByRole("button", { name: "Écouter le modèle" }).boundingBox();
  const voice = await page.getByRole("button", { name: "Écouter ma voix" }).boundingBox();
  expect(voice!.y).toBeGreaterThanOrEqual(model!.y + model!.height);
  await expect(page.locator(".pronunciation-section + h3")).toContainText("Fluidité de la parole");
  await expect(page.locator("#session-result")).not.toContainText("Utterance fluency");
  await page.reload();
  await expect(page.locator("#pronunciation-result")).toContainText("100% similarité");
  await page.locator("#language-select").selectOption("en");
  await expect(page.getByRole("button", { name: "Listen to my voice" })).toBeEnabled();
  await expect(page.locator(".pronunciation-section + h3")).toContainText("Utterance fluency");
  await expect(page.locator("#pronunciation-result")).toContainText("100% similarity");
});


test("the full dashboard and library translate in both directions", async ({ page }) => {
  await mock(page, true);
  await page.goto("/#drills");
  await page.locator("#language-select").selectOption("fr");
  await expect(page.locator("html")).toHaveAttribute("lang", "fr");
  await expect(page.locator("#library-title")).toHaveText("Bibliothèque");
  await expect(page.locator("#text-title")).toHaveAttribute("placeholder", "Un titre facile à retenir");
  await expect(page.locator("#record")).toHaveText("Commencer la lecture");
  await expect(page.locator("#trends")).toContainText("Votre progression commence");
  await expect(page.locator("#sessions")).toContainText("Vos sessions terminées");
  await page.locator("#text-title").fill("Speech rate");
  await page.locator("#language-select").selectOption("en");
  await expect(page.locator("#library-title")).toHaveText("Library");
  await expect(page.locator("#record")).toHaveText("Start reading");
  await expect(page.locator("#text-title")).toHaveValue("Speech rate");
  await expect(page.locator("#trends")).toContainText("Your progress starts");
});
