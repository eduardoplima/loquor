import { describe, expect, it } from "vitest";
import { EN, PT, type RehearsalStrings } from "./rehearsalStrings";

/** Every string the table produces, functions called with sample arguments. */
function texts(table: RehearsalStrings): string[] {
  const out: string[] = [];
  for (const value of Object.values(table)) {
    if (typeof value === "string") out.push(value);
    else if (typeof value === "function") {
      const fn = value as (...args: unknown[]) => unknown;
      const sample = fn.length >= 1 && fn === table.shortDate ? [new Date(2026, 10, 9, 10, 5)] : [2, "x", 3, "y", "z"];
      const result = fn(...sample);
      if (typeof result === "string") out.push(result);
    } else out.push(...Object.values(value as Record<string, string>));
  }
  return out;
}

describe("rehearsal string tables", () => {
  it("English has every key of the Portuguese table, of the same kind", () => {
    for (const key of Object.keys(PT) as (keyof RehearsalStrings)[]) {
      expect(EN, key).toHaveProperty(key);
      expect(typeof EN[key], key).toBe(typeof PT[key]);
    }
    expect(Object.keys(EN).sort()).toEqual(Object.keys(PT).sort());
    expect(Object.keys(EN.coverage).sort()).toEqual(Object.keys(PT.coverage).sort());
    expect(Object.keys(EN.status).sort()).toEqual(Object.keys(PT.status).sort());
  });

  it("no English text is left in Portuguese", () => {
    for (const text of texts(EN)) expect(text, text).not.toMatch(/[ãõçáéíóúâêô]|Ensaio|roteiro|slides? de /);
  });

  it("labels the backend's coverage codes in English", () => {
    expect(EN.coverage).toEqual({ completa: "complete", parcial: "partial", omitida: "omitted" });
    expect(PT.coverage).toEqual({ completa: "completa", parcial: "parcial", omitida: "omitida" });
  });

  it("formats dates, decimals and percentages per language", () => {
    const d = new Date(2026, 10, 9, 10, 5);
    expect(PT.shortDate(d)).toBe("09/11 10:05");
    expect(EN.shortDate(d)).toBe("9 Nov 10:05");
    expect(PT.percent(71)).toBe("71 %");
    expect(EN.percent(71)).toBe("71%");
    expect([PT.decimal, EN.decimal]).toEqual([",", "."]);
  });

  it("keeps the Portuguese key hints of index.html", () => {
    expect(PT.keysHtml).toBe(
      "<kbd>Espaço</kbd> começar / pausar / retomar · <kbd>→</kbd> próximo slide · <kbd>Esc</kbd> sai da edição; duas vezes: encerrar",
    );
  });
});
