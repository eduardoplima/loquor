import { expect, test } from "@playwright/test";

// Fake media device (launch args in playwright.config.ts) supplies a tone as mic input.
test("record → upload → normalized recording stored with capture verification", async ({
  page,
}) => {
  await page.goto("/");

  await page.selectOption("#mode", "spontaneous");
  await page.click("#record");
  await expect(page.locator("#status")).toContainText("Recording");
  await page.waitForTimeout(2000);
  await page.click("#record");

  await expect(page.locator("#status")).toContainText("stored", { timeout: 15000 });
  // Capture verification must be surfaced either way (ok or problems listed).
  await expect(page.locator("#status")).toContainText(/capture (verified|problems)/);

  // The session row appears with the chosen mode and default threshold.
  const row = page.locator("#sessions tbody tr").last();
  await expect(row).toContainText("spontaneous");
  await expect(row).toContainText("250 ms");
});

test("acoustic analysis panel renders after upload", async ({ page }) => {
  await page.goto("/");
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
