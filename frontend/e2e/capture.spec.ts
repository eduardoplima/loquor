import { expect, test } from "@playwright/test";

// Chromium's fake media device (launch args in playwright.config.ts) plays the speech
// fixture as the microphone. No real microphone is opened.
test("record → upload → normalized recording stored with capture verification", async ({
  page,
}) => {
  test.setTimeout(240000); // first spontaneous upload pays the cold ASR load (~21 s measured)
  await page.goto("/#drills");

  await page.click("#mode-speaking");
  await page.fill("#prep-seconds", "0"); // skip the prep countdown in this smoke test
  await page.fill("#record-seconds", "30");
  await page.click("#record");
  await expect(page.locator("#status")).toContainText("Recording");
  await page.waitForTimeout(2000);
  await page.click("#record");

  await expect(page.locator("#status")).toContainText("stored", {
    timeout: 120000,
  });
  // Capture verification must be surfaced either way (ok or problems listed).
  await expect(page.locator("#status")).toContainText(
    /Capture (verified|settings could not be verified)/,
  );

  // The session row appears with the chosen mode and default threshold.
  const row = page.locator("#sessions tbody tr").last();
  await expect(row).toContainText("Spontaneous");
  await expect(row).toContainText("250 ms");
});

test("acoustic analysis panel renders after upload", async ({ page }) => {
  await page.goto("/#drills");
  await page.click("#mode-speaking");
  await page.fill("#prep-seconds", "0");
  await page.click("#record");
  await page.waitForTimeout(1500);
  await page.click("#record");

  await expect(page.locator("#analysis")).toContainText("Acoustic analysis", {
    timeout: 20000,
  });
  await expect(page.locator("#analysis")).toContainText("Phonation time ratio");
  await expect(page.locator("#analysis")).toContainText("threshold 250 ms");
  await expect(page.locator("#analysis .histrow")).toHaveCount(4);
});

test("mode A reading flow renders marked-up passage", async ({
  page,
  request,
}) => {
  test.setTimeout(240000); // cold model load (CrisperWhisper + MMS_FA) happens server-side
  await request.post("/api/texts", {
    data: { title: "E2E Fox", body: "the quick brown fox" },
  });
  await page.goto("/#drills");
  await page.click("#mode-reading");
  await page.selectOption("#text-select", { label: "E2E Fox" });
  await expect(page.locator("#reference")).toContainText("the quick brown fox");

  await page.click("#record");
  await page.waitForTimeout(1500);
  await page.click("#record");

  // Real ASR runs server-side; the fake mic says something other than the passage, but
  // the passage must render every reference word with a diff class either way.
  await expect(page.locator("#result .passage")).toBeVisible({
    timeout: 120000,
  });
  await expect(page.locator("#result .passage .w")).toHaveCount(4, {
    timeout: 5000,
  });
  await expect(page.locator("#result .summary-strip")).toContainText(
    "accuracy",
  );
});

test("mode B spontaneous flow: prep, timed recording, metrics and timeline", async ({
  page,
  request,
}) => {
  test.setTimeout(240000);
  await request.post("/api/prompts", {
    data: { title: "E2E Prompt", body: "Describe your favourite meal." },
  });
  await page.goto("/#drills");
  await page.click("#mode-speaking");
  await page.fill("#prep-seconds", "1");
  await page.fill("#record-seconds", "5");
  await page.selectOption("#prompt-select", { label: "E2E Prompt" });

  await page.click("#record");
  await expect(page.locator("#reference")).toContainText("favourite meal");
  await expect(page.locator("#status")).toContainText("Recording", {
    timeout: 10000,
  });
  // auto-stops after the 5 s record window, then uploads and analyses
  await expect(page.locator("#result .timeline")).toBeVisible({
    timeout: 180000,
  });
  await expect(page.locator("#result")).toContainText("Mean length of run");
  await expect(page.locator("#result")).toContainText("Speech rate");
  await expect(page.locator("#result h2")).toContainText("E2E Prompt");
});

test("repair metrics panel shows confidence badges", async ({ page }) => {
  test.setTimeout(240000);
  await page.goto("/#drills");
  await page.click("#mode-speaking");
  await page.fill("#prep-seconds", "0");
  await page.fill("#record-seconds", "5"); // the input's min; begin() rejects anything lower
  await page.click("#record");
  await expect(page.locator("#result .timeline")).toBeVisible({
    timeout: 180000,
  });
  await expect(page.locator("#result")).toContainText("Filled pauses");
  await expect(page.locator("#result .conf").first()).toBeVisible();
});

test("trends views are strictly segregated by mode", async ({
  page,
  request,
}) => {
  test.setTimeout(240000);
  // Seed a complete speech recording via the API, independent of how much of the fake
  // mic's loop a timed take happens to catch.
  const fs = await import("node:fs");
  const session = await (
    await request.post("/api/sessions", { data: { mode: "spontaneous" } })
  ).json();
  const upload = await request.post(`/api/sessions/${session.id}/recordings`, {
    multipart: {
      audio: {
        name: "speech.wav",
        mimeType: "audio/wav",
        buffer: fs.readFileSync("../tests/fixtures/speech_gaps.wav"),
      },
      capture_meta: JSON.stringify({
        echoCancellation: false,
        noiseSuppression: false,
        autoGainControl: false,
      }),
    },
  });
  expect(upload.status()).toBe(201);

  await page.goto("/#drills");
  await page.click("#trend-b");
  await expect(page.locator("#trends")).toContainText("Mode B — spontaneous");
  await expect(page.locator("#trends")).toContainText("Speech rate");
  await expect(page.locator("#trends .trend-card svg").first()).toBeVisible();

  await page.click("#trend-a");
  await expect(page.locator("#trends")).toContainText("Mode A — read-aloud");
  // utterance-fluency metrics must never appear on the Mode A view
  await expect(page.locator("#trends")).not.toContainText("Speech rate");
  await expect(page.locator("#trends")).not.toContainText("Mean length of run");
});
