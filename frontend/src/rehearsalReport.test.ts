import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { RehearsalReport, SlideReport } from "./rehearsalApi";
import {
  checkpointsHtml,
  feedbackHtml,
  formatClock,
  formatDelta,
  renderRehearsalReport,
  sessionRowHtml,
  slidesHtml,
  slideTakeHtml,
  totalsHtml,
} from "./rehearsalReport";

// timelineHtml localises its legend through i18n, which reads the document language.
const realDocument = (globalThis as { document?: unknown }).document;
beforeEach(() => {
  (globalThis as { document?: unknown }).document = { documentElement: { lang: "en" } };
});
afterEach(() => {
  (globalThis as { document?: unknown }).document = realDocument;
});

const pauses = { count: 2, total_ms: 3000, mean_ms: 1500, max_ms: 2500, per_minute: 3.5, histogram: [] };

function slide(over: Partial<SlideReport> = {}, metrics: Partial<SlideReport["metrics"]> = {}): SlideReport {
  return {
    title: "Introdução",
    transcript: "olá a todos",
    text_before: "texto antes",
    text_after: "texto antes",
    edited: false,
    edits: [],
    analysis_status: "done",
    segments: [{ id: 11, part: 1, analysis_status: "done", duration_ms: 4000 }],
    timeline: [
      { kind: "speech", start_ms: 0, end_ms: 4000 },
      { kind: "silence", start_ms: 4000, end_ms: 6500 },
    ],
    metrics: {
      n: 1, target_s: 60, actual_s: 70, delta_s: 10, words_scripted: 100, words_spoken: 95,
      wpm_total: 118, wpm_speaking: 130, spoken_ratio: 0.9, phonation_ratio: 0.7,
      articulation_nuclei_per_s: 4, speech_rate_nuclei_per_s: 3.2, mean_run_nuclei: 7.5, runs: 4, nuclei: 20, pauses, long_pauses: [{ kind: "silence", start_ms: 65000, end_ms: 67500 }],
      leading_silence_ms: 500, trailing_silence_ms: 1000, skipped: false, analysed: true, recorded: true,
      speech_ms: 4000, window_ms: 6500, ...metrics,
    },
    ...over,
  };
}

function report(over: Partial<RehearsalReport> = {}): RehearsalReport {
  return {
    session_id: 1, started_at: "2026-11-09T10:00:00", finished_at: null, status: "finished",
    threshold_ms: 250, analysis_pending: 0, slides_edited: 0, slides: [slide()],
    checkpoints: [
      { slide_n: 5, planned_s: 300, actual_s: 380, delta_s: 80 },
      { slide_n: 10, planned_s: 600, actual_s: 520, delta_s: -80 },
      { slide_n: 15, planned_s: 900, actual_s: 910, delta_s: 10 },
    ],
    totals: {
      target_s: 2035, actual_s: 760, delta_s: 12, words_scripted: 300, words_spoken: 280,
      wpm_total: 118, phonation_ratio: 0.71, speech_rate_nuclei_per_s: 3.4, mean_run_nuclei: 8.25, runs: 9, pauses,
      crutch_words: { né: 3, tipo: 1 }, crutch_caveat: "Contagem aproximada.",
    },
    feedback_status: "none", feedback: null, feedback_error: null, feedback_model: null,
    ...over,
  };
}

describe("clock formatting", () => {
  it("formats m:ss", () => {
    expect(formatClock(85)).toBe("1:25");
    expect(formatClock(59.6)).toBe("1:00");
  });
  it("shows the delta sign", () => {
    expect(formatDelta(12)).toBe("+0:12");
    expect(formatDelta(-12)).toBe("−0:12");
    expect(formatDelta(0)).toBe("0:00");
  });
});

describe("totalsHtml", () => {
  it("shows time, pace, phonation, pauses and crutch words", () => {
    const h = totalsHtml(report());
    expect(h).toContain("12:40 de 33:55 (+0:12)");
    expect(h).toContain("ritmo 118 ppm, alvo 120");
    expect(h).toContain("fonação 71 %");
    expect(h).toContain("280/300");
    expect(h).toContain("né ×3, tipo ×1");
    expect(h).toContain("Contagem aproximada.");
  });
  it("renders null as a dash and omits empty crutch words", () => {
    const r = report();
    r.totals.wpm_total = null;
    r.totals.phonation_ratio = null;
    r.totals.crutch_words = {};
    const h = totalsHtml(r);
    expect(h).toContain("ritmo — ppm");
    expect(h).toContain("fonação —");
    expect(h).not.toContain("Contagem aproximada.");
  });
});

describe("checkpointsHtml", () => {
  it("marks late and early rows beyond 60 s", () => {
    const h = checkpointsHtml(report());
    expect(h).toMatch(/class="late"[^]*?\+1:20/);
    expect(h).toMatch(/class="early"[^]*?−1:20/);
    expect(h.match(/class="late"/g)).toHaveLength(1);
    expect(h.match(/class="early"/g)).toHaveLength(1);
  });
});

describe("slidesHtml", () => {
  it("shows a row with timeline, transition silence, long pauses and transcript", () => {
    const h = slidesHtml(report());
    expect(h).toContain("S1");
    expect(h).toContain("Introdução");
    expect(h).toContain("1,5 s");
    expect(h).toContain("1:05–1:08");
    expect(h).toContain("Antes do ensaio");
    expect(h).toContain("olá a todos");
    expect(h).toContain("timeline");
  });
  it("labels the edge silence column as such", () => {
    const h = slidesHtml(report());
    expect(h).toContain("Silêncio nas bordas");
    expect(h).not.toContain("transição");
  });
  it("offers a ▶ per slide that has audio, none for a slide without", () => {
    expect(slidesHtml(report())).toContain(
      '<button class="rehearsal-play-slide" type="button" data-slide="1" aria-label="Ouvir S1">▶</button>',
    );
    const h = slidesHtml(report({ slides: [slide({ analysis_status: "none", segments: [] })] }));
    expect(h).not.toContain("rehearsal-play-slide");
  });
  it("says pulado for skipped slides", () => {
    expect(slidesHtml(report({ slides: [slide({}, { skipped: true })] }))).toContain("pulado");
  });
  it("says não gravado for a slide with no segment, never pulado", () => {
    const h = slidesHtml(
      report({
        slides: [
          slide(
            { analysis_status: "none", segments: [], timeline: [], transcript: null },
            { recorded: false, skipped: false, analysed: false },
          ),
        ],
      }),
    );
    expect(h).toContain("não gravado");
    expect(h).not.toContain("pulado");
  });
  it("offers Reprocessar for each failed segment only", () => {
    const h = slidesHtml(
      report({
        slides: [
          slide({
            analysis_status: "failed",
            transcript: null,
            segments: [
              { id: 21, part: 1, analysis_status: "failed", duration_ms: 4000 },
              { id: 22, part: 2, analysis_status: "done", duration_ms: 4000 },
              { id: 23, part: 3, analysis_status: "failed", duration_ms: 4000 },
            ],
          }),
        ],
      }),
    );
    expect(h).toContain("sem transcrição");
    expect(h).toContain('<button class="rehearsal-reanalyze" type="button" data-segment="21">Reprocessar</button>');
    expect(h).toContain('data-segment="23"');
    expect(h).not.toContain('data-segment="22"');
    expect(h.match(/data-segment="21"/g)).toHaveLength(1); // the status cell only, not the texts row
    expect(slidesHtml(report())).not.toContain("rehearsal-reanalyze");
  });
  it("says sem transcrição for failed analysis and analisando for pending", () => {
    expect(slidesHtml(report({ slides: [slide({ analysis_status: "failed", transcript: null })] }))).toContain(
      "sem transcrição",
    );
    expect(slidesHtml(report({ slides: [slide({ analysis_status: "running" })] }))).toContain("analisando…");
  });
});

describe("texts row and totals additions", () => {
  it("shows three headings and says unedited slides have no edit", () => {
    const h = slidesHtml(report());
    for (const t of ["Antes do ensaio", "Roteiro final", "O que você disse"]) expect(h).toContain(t);
    expect(h).toContain("sem edição nesta tomada");
    expect(h).toContain("texto antes");
    expect(h).not.toContain("Transcrição");
    expect(h).toContain("núcleos/s");
    expect(h).toContain("3,2");
    expect(h).toContain("7,5");
  });
  it("shows both texts and the edit log for an edited slide", () => {
    const h = slidesHtml(report({ slides: [slide({
      edited: true, text_before: "velho\n\nsegundo", text_after: "novo<b>",
      edits: [{ id: 1, part: 1, elapsed_ms: 61000, created_at: "x" }],
    })] }));
    expect(h).toContain("velho");
    expect(h).toContain("<p>segundo</p>");
    expect(h).toContain("novo&lt;b&gt;");
    expect(h).not.toContain("sem edição nesta tomada");
    expect(h).toContain("Editado 1× (aos 1:01, parte 1)");
  });
  it("escapes the texts", () => {
    const h = slidesHtml(report({ slides: [slide({ text_before: "<i>a</i>" })] }));
    expect(h).toContain("&lt;i&gt;a&lt;/i&gt;");
  });
  it("puts the status text in the spoken cell without a transcript", () => {
    const h = slidesHtml(report({ slides: [slide({ analysis_status: "failed", transcript: null,
      segments: [{ id: 11, part: 1, analysis_status: "failed", duration_ms: 4000 }] })] }));
    expect(h).toContain("O que você disse");
    expect(h).toContain("sem transcrição");
    expect(h).toContain("rehearsal-reanalyze");
  });
  it("totals carry fluency metrics, edit summary and download link", () => {
    const h = totalsHtml(report({ slides_edited: 1 }));
    expect(h).toContain("Núcleos/s");
    expect(h).toContain("Corrida média");
    expect(h).toContain("1 slide editado nesta tomada");
    expect(h).toContain('href="/api/rehearsal/script/download"');
    expect(h).toContain("Baixar roteiro atual (.md)");
    expect(totalsHtml(report())).toContain("Nenhum slide editado nesta tomada");
    expect(totalsHtml(report({ slides_edited: 3 }))).toContain("3 slides editados nesta tomada");
  });
});

describe("feedbackHtml", () => {
  it("pending", () => {
    expect(feedbackHtml(report({ feedback_status: "pending" }))).toContain("Aguardando parecer…");
  });
  it("unavailable and failed carry the error and a retry button", () => {
    for (const s of ["unavailable", "failed"] as const) {
      const h = feedbackHtml(report({ feedback_status: s, feedback_error: "sem <rede>" }));
      expect(h).toContain("sem &lt;rede&gt;");
      expect(h).toContain('id="rehearsal-feedback-retry"');
      expect(h).toContain("Tentar de novo");
    }
  });
  it("none", () => {
    expect(feedbackHtml(report())).toContain("Parecer desativado.");
  });
  it("done renders lists and coverage badges", () => {
    const h = feedbackHtml(
      report({
        feedback_status: "done",
        feedback: {
          overall: { strengths: ["clara"], issues: ["longa"], suggestions: ["cortar"] },
          slides: [
            { n: 1, coverage: "completa", missed_points: [], digressions: [], note: "ok" },
            { n: 2, coverage: "parcial", missed_points: ["ponto A"], digressions: ["desvio B"], note: "n2" },
            { n: 3, coverage: "omitida", missed_points: [], digressions: [], note: "n3" },
          ],
        },
      }),
    );
    for (const c of ["completa", "parcial", "omitida"])
      expect(h).toContain(`<span class="coverage coverage-${c}">${c}</span>`);
    for (const w of ["Pontos fortes", "Problemas", "Sugestões", "clara", "longa", "cortar", "ponto A", "desvio B"])
      expect(h).toContain(w);
  });
});

describe("escaping and coverage validation", () => {
  it("escapes slide title and transcript", () => {
    const h = slidesHtml(report({ slides: [slide({ title: "<b>T</b>", transcript: "x <b>y</b>" })] }));
    expect(h).toContain("&lt;b&gt;T&lt;/b&gt;");
    expect(h).toContain("x &lt;b&gt;y&lt;/b&gt;");
    expect(h).not.toContain("<b>");
  });
  it("renders an unknown coverage as a dash without a class", () => {
    const h = feedbackHtml(
      report({
        feedback_status: "done",
        feedback: {
          overall: { strengths: [], issues: [], suggestions: [] },
          slides: [{ n: 1, coverage: 'x" onload="1' as never, missed_points: [], digressions: [], note: "" }],
        },
      }),
    );
    expect(h).toContain('<span class="coverage">—</span>');
    expect(h).not.toContain("onload");
  });
});

describe("sessionRowHtml", () => {
  const row = {
    id: 7, started_at: "2026-11-09T21:05:00", finished_at: null, status: "finished" as const,
    total_actual_s: 760, total_target_s: 2035, slides_recorded: 12,
  };
  it("links to the report with date, status, slides and clocks", () => {
    const d = new Date(row.started_at);
    const p = (n: number) => String(n).padStart(2, "0");
    const when = `${p(d.getDate())}/${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`;
    const h = sessionRowHtml(row, 35);
    expect(h).toContain('href="#rehearsal-report=7"');
    expect(h).toContain(when);
    expect(h).toContain("concluído");
    expect(h).toContain("12/35 slides");
    expect(h).toContain("12:40 de 33:55");
  });
  it("uses Portuguese status words and omits the total when unknown", () => {
    expect(sessionRowHtml({ ...row, status: "recording" }, null)).toContain("em andamento");
    expect(sessionRowHtml({ ...row, status: "abandoned" }, null)).toContain("abandonado");
    expect(sessionRowHtml(row, null)).toContain("12 slides");
    expect(sessionRowHtml(row, null)).not.toContain("12/");
  });
});

describe("renderRehearsalReport", () => {
  const noop = () => {};

  it("wires the retry button to the action", () => {
    let handler: (() => void) | undefined;
    let selected = "";
    const container = {
      innerHTML: "",
      querySelector(sel: string) {
        selected = sel;
        return { addEventListener: (_: string, fn: () => void) => (handler = fn) };
      },
      querySelectorAll: () => [],
    };
    let calls = 0;
    renderRehearsalReport(
      container as unknown as HTMLElement,
      report({ feedback_status: "failed", feedback_error: "x" }),
      { retryFeedback: () => calls++, reanalyze: noop },
    );
    expect(container.innerHTML).toContain("rehearsal-feedback-retry");
    expect(selected).toBe("#rehearsal-feedback-retry");
    handler?.();
    expect(calls).toBe(1);
  });

  it("wires each Reprocessar button to reanalyze its segment, once", () => {
    let selectedAll = "";
    const buttons = [21, 23].map((id) => {
      const button = {
        dataset: { segment: String(id) },
        disabled: false,
        handler: undefined as (() => void) | undefined,
        addEventListener: (_: string, fn: () => void) => (button.handler = fn),
      };
      return button;
    });
    const container = {
      innerHTML: "",
      querySelector: () => null,
      querySelectorAll(sel: string) {
        selectedAll = sel;
        return buttons;
      },
    };
    const asked: number[] = [];
    renderRehearsalReport(container as unknown as HTMLElement, report(), {
      retryFeedback: noop,
      reanalyze: (id) => asked.push(id),
    });
    expect(selectedAll).toBe(".rehearsal-reanalyze");
    buttons[1].handler?.();
    buttons[0].handler?.();
    expect(asked).toEqual([23, 21]);
    expect(buttons.every((b) => b.disabled)).toBe(true);
  });
});

describe("single-slide takes", () => {
  it("offers feedback on demand instead of saying it is off", () => {
    const h = feedbackHtml(report({ slide_n: 3 }));
    expect(h).toContain('id="rehearsal-feedback-retry"');
    expect(h).toContain("Pedir parecer");
    expect(h).not.toContain("Parecer desativado.");
    // a whole run with feedback off is unchanged
    expect(feedbackHtml(report({ slide_n: null }))).not.toContain("rehearsal-feedback-retry");
  });
  it("heads the report with the slide and a record-again button", () => {
    const h = slideTakeHtml(report({ slide_n: 3 }));
    expect(h).toContain("S3");
    expect(h).toContain('class="rehearsal-record-again primary"');
    expect(h).toContain("Gravar o S3 de novo");
    expect(slideTakeHtml(report())).toBe("");
  });
  it("labels the take in the sessions list, never as n of total slides", () => {
    const row = {
      id: 8, started_at: "2026-11-09T21:05:00", finished_at: null, status: "finished" as const,
      total_actual_s: 50, total_target_s: 60, slides_recorded: 1, slide_n: 3,
    };
    const h = sessionRowHtml(row, 35);
    expect(h).toContain("só S3");
    expect(h).not.toContain("1/35");
    expect(h).toContain("0:50 de 1:00");
  });
});
