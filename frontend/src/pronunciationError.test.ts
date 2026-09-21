import { expect, it, vi, afterEach } from "vitest";
import { assessPronunciation, PronunciationError } from "./api";
import { pronunciationErrorMessage } from "./pronunciationError";

afterEach(() => vi.unstubAllGlobals());
it("preserves API error codes and translates the actual cause", async () => {
  vi.stubGlobal("document", { documentElement: { lang: "fr" } });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 422, json: async () => ({ detail: { code: "invalid_duration", message: "Too long" } }) }));
  let failure: unknown;
  try { await assessPronunciation(4); } catch (error) { failure = error; }
  expect(failure).toBeInstanceOf(PronunciationError);
  expect(pronunciationErrorMessage(failure)).toContain("0,25 et 300 secondes");
  document.documentElement.lang = "en";
  expect(pronunciationErrorMessage(failure)).toContain("0.25 and 300 seconds");
  expect(pronunciationErrorMessage(new PronunciationError("alignment_unavailable", ""))).toContain("word timings");
  expect(pronunciationErrorMessage(new TypeError("Network"))).toContain("Check the server");
});
