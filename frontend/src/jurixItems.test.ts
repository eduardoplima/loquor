import { describe, expect, it } from "vitest";
import type { JurixItem, WeakWord } from "./jurixApi";
import {
  filterWeakWords,
  groupByBlock,
  groupByCategory,
  groupsFor,
  itemForWord,
  itemsOf,
  listHash,
  nextWeakest,
  parseJurixHash,
  progress,
} from "./jurixItems";

function item(id: string, over: Partial<JurixItem> = {}): JurixItem {
  return {
    id, kind: "term", source: "terms", block_n: null, block_title: null, category: "Models",
    note: null, display: id, spoken: id, attempts: 0, last_score: null, best_score: null,
    last_attempt_id: null, ...over,
  };
}
const done = (id: string, best: number, over: Partial<JurixItem> = {}) =>
  item(id, { attempts: 1, last_score: best, best_score: best, ...over });

describe("grouping", () => {
  const items = [
    item("a", { category: "Models" }),
    item("b", { category: "Metrics" }),
    item("c", { category: "Models" }),
    item("n1", { kind: "number" }),
    item("s2", { kind: "sentence", source: "talk", block_n: 2, block_title: "Method" }),
    item("s1", { kind: "sentence", source: "talk", block_n: 1, block_title: "Intro" }),
    item("s1b", { kind: "sentence", source: "talk", block_n: 1, block_title: "Intro" }),
    item("p", { kind: "sentence", source: "pitch-1", block_n: 1 }),
  ];

  it("filters by kind and sentence source", () => {
    expect(itemsOf(items, { kind: "term" }).map((i) => i.id)).toEqual(["a", "b", "c"]);
    expect(itemsOf(items, { kind: "number" }).map((i) => i.id)).toEqual(["n1"]);
    expect(itemsOf(items, { kind: "sentence", source: "talk" }).map((i) => i.id)).toEqual([
      "s2", "s1", "s1b",
    ]);
  });

  it("groups terms by category in order of appearance", () => {
    const groups = groupByCategory(itemsOf(items, { kind: "term" }));
    expect(groups.map((g) => [g.title, g.items.map((i) => i.id)])).toEqual([
      ["Models", ["a", "c"]],
      ["Metrics", ["b"]],
    ]);
  });

  it("groups sentences by block number, not appearance", () => {
    const groups = groupByBlock(itemsOf(items, { kind: "sentence", source: "talk" }));
    expect(groups.map((g) => g.title)).toEqual(["S1 — Intro", "S2 — Method"]);
    expect(groups[0].items.map((i) => i.id)).toEqual(["s1", "s1b"]);
  });

  it("uses a bare block title when the block has none", () => {
    const groups = groupsFor(items, { kind: "sentence", source: "pitch-1" });
    expect(groups.map((g) => g.title)).toEqual(["S1"]);
  });

  it("puts uncategorised terms under Other", () => {
    expect(groupByCategory([item("x", { category: null })])[0].title).toBe("Other");
  });
});

describe("progress", () => {
  it("counts attempted items and averages best scores", () => {
    const p = progress([done("a", 80), done("b", 60), item("c")]);
    expect(p).toEqual({ done: 2, total: 3, meanBest: 70 });
  });
  it("has no mean when nothing is scored", () => {
    expect(progress([item("a")])).toEqual({ done: 0, total: 1, meanBest: null });
    expect(progress([])).toEqual({ done: 0, total: 0, meanBest: null });
  });
  it("counts an attempt without a score as done but leaves it out of the mean", () => {
    const unscored = item("u", { attempts: 2 });
    expect(progress([unscored, done("a", 90)])).toEqual({ done: 2, total: 2, meanBest: 90 });
  });
});

describe("nextWeakest", () => {
  it("prefers unattempted items, in list order", () => {
    const items = [done("a", 10), item("b"), item("c")];
    expect(nextWeakest(items)?.id).toBe("b");
  });
  it("then the lowest best score", () => {
    expect(nextWeakest([done("a", 90), done("b", 40), done("c", 70)])?.id).toBe("b");
  });
  it("ranks an attempted-but-unscored item below any scored one", () => {
    const unscored = item("u", { attempts: 1 });
    expect(nextWeakest([done("a", 5), unscored])?.id).toBe("u");
  });
  it("skips the item just drilled when others exist", () => {
    const items = [done("a", 10), done("b", 50)];
    expect(nextWeakest(items, "a")?.id).toBe("b");
    expect(nextWeakest([done("a", 10)], "a")?.id).toBe("a");
  });
  it("is null for an empty list", () => {
    expect(nextWeakest([])).toBeNull();
  });
});

describe("weak words", () => {
  const w = (word: string, mean_score: number, n: number, item_ids: string[] = []): WeakWord => ({
    word, mean_score, n, item_ids,
  });

  it("drops function words and single observations", () => {
    const out = filterWeakWords([w("the", 20, 5), w("And", 25, 3), w("threshold", 40, 2), w("rare", 10, 1)]);
    expect(out.map((x) => x.word)).toEqual(["threshold"]);
  });
  it("orders weakest first and caps at 20", () => {
    const many = Array.from({ length: 30 }, (_, i) => w(`word${i}`, 100 - i, 2));
    const out = filterWeakWords(many);
    expect(out).toHaveLength(20);
    expect(out[0].word).toBe("word29");
  });
  it("links a word to its term when it has one, else its first item", () => {
    const items = [item("s", { kind: "sentence" }), item("t")];
    expect(itemForWord(w("x", 1, 2, ["s", "t"]), items)?.id).toBe("t");
    expect(itemForWord(w("x", 1, 2, ["s"]), items)?.id).toBe("s");
    expect(itemForWord(w("x", 1, 2, ["gone"]), items)).toBeNull();
  });
});

describe("hashes", () => {
  it("builds the list hash", () => {
    expect(listHash({ kind: "term" })).toBe("#jurix-terms");
    expect(listHash({ kind: "number" })).toBe("#jurix-numbers");
    expect(listHash({ kind: "sentence", source: "pitch-3" })).toBe("#jurix-sentences=pitch-3");
  });
  it("parses JURIX hashes and ignores the rest", () => {
    expect(parseJurixHash("#jurix")).toEqual({ view: "overview" });
    expect(parseJurixHash("#jurix-terms")).toEqual({ view: "list", spec: { kind: "term" } });
    expect(parseJurixHash("#jurix-sentences=pitch-1")).toEqual({
      view: "list", spec: { kind: "sentence", source: "pitch-1" },
    });
    expect(parseJurixHash("#jurix-rehearsal=talk")).toEqual({ view: "rehearsal", slug: "talk" });
    expect(parseJurixHash("#jurix-sentences=")).toBeNull();
    expect(parseJurixHash("#rehearsal")).toBeNull();
  });
});
