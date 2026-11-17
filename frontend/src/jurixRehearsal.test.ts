import { describe, expect, it } from "vitest";
import { parseJurixHash, rehearsalUnavailableMessage, scriptTargetSeconds } from "./jurixItems";

describe("parseJurixHash: timed rehearsal", () => {
  it("the take, the script review and a report", () => {
    expect(parseJurixHash("#jurix-rehearsal=pitch-1")).toEqual({ view: "rehearsal", slug: "pitch-1" });
    expect(parseJurixHash("#jurix-rehearsal-script=talk")).toEqual({ view: "rehearsal", slug: "talk", target: "script" });
    expect(parseJurixHash("#jurix-rehearsal-report=pitch-3:12")).toEqual({ view: "rehearsal", slug: "pitch-3", target: 12 });
  });
  it("rejects malformed rehearsal hashes and never takes the defence rehearsal's", () => {
    for (const hash of [
      "#jurix-rehearsal=",
      "#jurix-rehearsal-script",
      "#jurix-rehearsal-report=talk",
      "#jurix-rehearsal-report=12",
      "#jurix-rehearsal-report=talk:",
      "#rehearsal",
      "#rehearsal-script",
      "#rehearsal-report=12",
    ])
      expect(parseJurixHash(hash), hash).toBeNull();
  });
});

describe("rehearsalUnavailableMessage", () => {
  it("409: the content lint", () => {
    expect(rehearsalUnavailableMessage(409, "The JURIX content has lint errors; fix them first.")).toContain("lint-clean");
  });
  it("404: unconfigured, or no run-through for this script", () => {
    expect(rehearsalUnavailableMessage(404, "JURIX content is not configured (LOQUOR_JURIX_DIR).")).toContain(
      "Set LOQUOR_JURIX_DIR",
    );
    expect(rehearsalUnavailableMessage(404, "Not Found")).toBe("There is no timed rehearsal for this script (Not Found).");
  });
  it("anything else is left to the view's status line", () => {
    expect(rehearsalUnavailableMessage(500, "boom")).toBeNull();
    expect(rehearsalUnavailableMessage(422, "x")).toBeNull();
  });
});

describe("scriptTargetSeconds", () => {
  it("sums the blocks' targets, null when one is missing", () => {
    expect(scriptTargetSeconds([{ target_s: 30 }, { target_s: 45 }])).toBe(75);
    expect(scriptTargetSeconds([{ target_s: 30 }, { target_s: null }])).toBeNull();
    expect(scriptTargetSeconds([])).toBe(0);
  });
});
