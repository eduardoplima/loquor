import { describe, expect, it } from "vitest";
import { BLOCK_BREAKING_LINE } from "./rehearsalApi";
import { EMPTY_TEXT, decideSave, headerHtml, savedAt, scriptRowHtml, wordCount } from "./rehearsalScriptView";

const slide = { n: 2, title: "Divisor <b>", target_s: 65, text: "Começo.\n\nSegunda linha.", word_count: 3 };
const script = { title: "Ensaio", slides: [slide], checkpoints: [], total_target_s: 125 };

describe("decideSave", () => {
  it("unchanged after normalisation sends nothing", () => {
    expect(decideSave('  "Começo."\n', "Começo.")).toEqual({ kind: "unchanged" });
  });
  it("refuses a block-breaking line and an empty text, keeps the typed value", () => {
    expect(decideSave("Texto.\n## x", "Começo.")).toEqual({ kind: "refused", message: BLOCK_BREAKING_LINE });
    expect(decideSave("Texto.\n---", "Começo.")).toEqual({ kind: "refused", message: BLOCK_BREAKING_LINE });
    expect(decideSave('  ""  ', "Começo.")).toEqual({ kind: "refused", message: EMPTY_TEXT });
  });
  it("saves the normalised text", () => {
    expect(decideSave(' "Novo.\n\n\n\nFim." ', "Começo.")).toEqual({ kind: "save", text: "Novo.\n\nFim." });
  });
});

describe("wordCount and savedAt", () => {
  it("counts whitespace tokens of the normalised text", () => {
    expect(wordCount("  a  b\n\nc ")).toBe(3);
    expect(wordCount("   ")).toBe(0);
  });
  it("formats the local time", () => {
    expect(savedAt(new Date(2026, 10, 11, 9, 5))).toBe("✓ salvo 09:05");
  });
});

describe("html", () => {
  it("header has the title, count, total and download link", () => {
    const html = headerHtml(script);
    expect(html).toContain("Ensaio · 1 slides · 2:05");
    expect(html).toContain('href="/api/rehearsal/script/download" download');
    expect(html).toContain('<a href="#rehearsal">← Ensaio</a>');
  });
  it("a row has an src-less iframe with the deck and a plain box without", () => {
    const withDeck = scriptRowHtml(slide, true);
    expect(withDeck).toContain('<section class="script-row" data-slide="2">');
    expect(withDeck).toMatch(/<iframe[^>]*data-slide="2"[^>]*>/);
    expect(withDeck).not.toContain("src=");
    expect(withDeck).toContain("S2 — Divisor &lt;b&gt;");
    expect(withDeck).toContain("⏱ 1:05");
    expect(withDeck).toContain('<span class="script-words">3</span> palavras');
    expect(withDeck).toContain('<textarea class="script-text" data-slide="2" rows="4">Começo.\n\nSegunda linha.</textarea>');
    const noDeck = scriptRowHtml(slide, false);
    expect(noDeck).not.toContain("<iframe");
    expect(noDeck).toContain('<div class="script-thumb-none">S2</div>');
  });
});
