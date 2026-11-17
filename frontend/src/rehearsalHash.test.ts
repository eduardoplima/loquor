import { describe, expect, it } from "vitest";
import { parseRehearsalHash, rehearsalHashes } from "./rehearsalHash";

describe("rehearsalHashes", () => {
  it("unkeyed: the defence rehearsal's hashes", () => {
    const h = rehearsalHashes("rehearsal");
    expect([h.home, h.script, h.report(7)]).toEqual(["#rehearsal", "#rehearsal-script", "#rehearsal-report=7"]);
  });
  it("keyed: a JURIX script's hashes", () => {
    const h = rehearsalHashes("jurix-rehearsal", "pitch-1");
    expect([h.home, h.script, h.report(12)]).toEqual([
      "#jurix-rehearsal=pitch-1",
      "#jurix-rehearsal-script=pitch-1",
      "#jurix-rehearsal-report=pitch-1:12",
    ]);
  });
});

describe("parseRehearsalHash", () => {
  it("round-trips what rehearsalHashes builds", () => {
    for (const [prefix, key] of [["rehearsal", undefined], ["jurix-rehearsal", "talk"]] as const) {
      const h = rehearsalHashes(prefix, key);
      const keyed = key !== undefined;
      expect(parseRehearsalHash(h.home, prefix, keyed)).toEqual({ key, target: undefined });
      expect(parseRehearsalHash(h.script, prefix, keyed)).toEqual({ key, target: "script" });
      expect(parseRehearsalHash(h.report(3), prefix, keyed)).toEqual({ key, target: 3 });
    }
  });
  it("rejects other hashes", () => {
    for (const hash of ["#rehearsal=x", "#rehearsal-report=", "#rehearsal-report=x", "#rehearsals", "#jurix"])
      expect(parseRehearsalHash(hash, "rehearsal", false), hash).toBeNull();
    for (const hash of [
      "#jurix-rehearsal",
      "#jurix-rehearsal=",
      "#jurix-rehearsal-report=talk",
      "#jurix-rehearsal-report=12",
      "#jurix-rehearsal-report=talk:x",
      "#jurix-rehearsal=a:b",
      "#rehearsal",
    ])
      expect(parseRehearsalHash(hash, "jurix-rehearsal", true), hash).toBeNull();
  });
});
