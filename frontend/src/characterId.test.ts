import { expect, it } from "vitest";
import { characterId } from "./gameApi";

it("turns a display name into a slug the backend accepts", () => {
  expect(characterId("Maren", 0)).toBe("maren");
  expect(characterId("Mr Okafor", 1)).toBe("mr_okafor");
  expect(characterId("Étienne", 0)).toBe("etienne");
  expect(characterId("3PO", 0)).toBe("c1_3po");
  expect(characterId("Narrator", 0)).toBe("narrator_character");
  expect(characterId("a".repeat(40), 0)).toHaveLength(24);
});
