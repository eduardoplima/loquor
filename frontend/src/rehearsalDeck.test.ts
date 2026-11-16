import { describe, expect, it } from "vitest";

import { DECK_URL } from "./rehearsalDeck";

describe("DECK_URL", () => {
  it("keeps reveal out of scroll view in the 220px thumbnails", () => {
    // reveal 5.2 switches to scroll view below scrollActivationWidth (435px by default);
    // there slide() only scrolls and the index read back drifts, so S19+ showed S18+.
    const params = new URL(DECK_URL, "http://x").searchParams;
    expect(params.get("scrollActivationWidth")).toBe("0");
    expect(params.get("hash")).toBe("false");
  });
});
