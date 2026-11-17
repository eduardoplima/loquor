import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { RehearsalReport, SlideReport } from "./rehearsalApi";
import { jurixRehearsalContext } from "./rehearsalContext";
import { buildPlaylist, playerHtml, playerLabel } from "./rehearsalPlayer";
import { checkpointsHtml, feedbackHtml, sessionRowHtml, slidesHtml, totalsHtml } from "./rehearsalReport";
import { decideSave, headerHtml, savedAt, scriptRowHtml } from "./rehearsalScriptView";

// The JURIX run-through's report, player and script review: the same renderers as the
// defence rehearsal, with the English context.

const ctx = jurixRehearsalContext("pitch-1");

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
    title: "Opening",
    transcript: "good morning",
    text_before: "Good morning.",
    text_after: "Good morning, all.",
    edited: true,
    edits: [{ id: 1, part: 2, elapsed_ms: 61000, created_at: "2026-11-17T10:01:01" }],
    analysis_status: "done",
    segments: [
      { id: 11, part: 1, analysis_status: "done", duration_ms: 4000 },
      { id: 12, part: 2, analysis_status: "done", duration_ms: 2000 },
    ],
    timeline: [{ kind: "speech", start_ms: 0, end_ms: 4000 }],
    metrics: {
      n: 1, target_s: 60, actual_s: 70, delta_s: 10, words_scripted: 100, words_spoken: 95,
      wpm_total: 118, wpm_speaking: 130, spoken_ratio: 0.9, phonation_ratio: 0.7,
      articulation_nuclei_per_s: 4, speech_rate_nuclei_per_s: 3.2, mean_run_nuclei: 7.5, runs: 4, nuclei: 20,
      pauses, long_pauses: [{ kind: "silence", start_ms: 65000, end_ms: 67500 }],
      leading_silence_ms: 500, trailing_silence_ms: 1000, skipped: false, analysed: true, recorded: true,
      speech_ms: 4000, window_ms: 6500, ...metrics,
    },
    ...over,
  };
}

function report(over: Partial<RehearsalReport> = {}): RehearsalReport {
  return {
    session_id: 4, started_at: "2026-11-17T10:00:00", finished_at: null, status: "finished",
    threshold_ms: 250, analysis_pending: 0, slides_edited: 1, slides: [slide()],
    checkpoints: [{ slide_n: 1, planned_s: 60, actual_s: 70, delta_s: 10 }],
    totals: {
      target_s: 60, actual_s: 70, delta_s: 10, words_scripted: 100, words_spoken: 95,
      wpm_total: 118, phonation_ratio: 0.71, speech_rate_nuclei_per_s: 3.4, mean_run_nuclei: 8.25, runs: 9, pauses,
      crutch_words: { um: 2, so: 1 }, crutch_caveat: "Estimated count.",
    },
    feedback_status: "done",
    feedback: {
      overall: { strengths: ["clear"], issues: ["long"], suggestions: ["cut"] },
      slides: [
        { n: 1, coverage: "completa", missed_points: [], digressions: [], note: "ok" },
        { n: 2, coverage: "parcial", missed_points: ["point A"], digressions: ["aside"], note: "n2" },
        { n: 3, coverage: "omitida", missed_points: [], digressions: [], note: "n3" },
      ],
    },
    feedback_error: null, feedback_model: "sonnet",
    ...over,
  };
}

const PORTUGUESE = /[ãõçáéíóú]|Tempo|Ritmo|ppm|Parecer|Roteiro|Reprocessar| de \d/;

describe("English report", () => {
  it("totals: English labels, decimal point, the pace target and the script's download", () => {
    const h = totalsHtml(report(), ctx);
    expect(h).toContain("<span>Time</span><strong>1:10 of 1:00 (+0:10)</strong>");
    expect(h).toContain("pace 118 wpm, target 120");
    expect(h).toContain("phonation 71%");
    expect(h).toContain("<small>spoken/script</small>");
    expect(h).toContain("(3.5/min)");
    expect(h).toContain("8.3 nuclei");
    expect(h).toContain("1 block edited in this take");
    expect(h).toContain('<a href="/api/jurix/rehearsal/pitch-1/script/download" download>Download current script (.md)</a>');
    expect(h).toContain("Fillers: um ×2, so ×1");
    expect(h).not.toMatch(PORTUGUESE);
  });

  it("the pace target is the context's", () => {
    expect(totalsHtml(report(), { ...ctx, paceWpm: 140 })).toContain("target 140");
  });

  it("checkpoints and slides", () => {
    expect(checkpointsHtml(report(), ctx)).toContain("<th>Block</th><th>Planned</th><th>Actual</th><th>Off by</th>");
    const h = slidesHtml(report(), ctx);
    expect(h).toContain("<h3>Blocks</h3>");
    expect(h).toContain("<th>Actual / planned</th>");
    expect(h).toContain("(max 2.5 s)");
    expect(h).toContain("1.5 s"); // edges
    expect(h).toContain("Long pauses: 1:05–1:08");
    expect(h).toContain('aria-label="Listen to S1"');
    expect(h).toContain("Edited 1× (at 1:01, part 2)");
    for (const w of ["Before the take", "Final script", "What you said"]) expect(h).toContain(w);
    expect(h).not.toMatch(PORTUGUESE);
  });

  it("slide statuses", () => {
    expect(slidesHtml(report({ slides: [slide({ analysis_status: "none", segments: [] })] }), ctx)).toContain("not recorded");
    expect(slidesHtml(report({ slides: [slide({}, { skipped: true })] }), ctx)).toContain("skipped");
    expect(slidesHtml(report({ slides: [slide({ analysis_status: "running" })] }), ctx)).toContain("analysing…");
    const failed = slidesHtml(
      report({ slides: [slide({ analysis_status: "failed", transcript: null, segments: [{ id: 5, part: 1, analysis_status: "failed", duration_ms: 1 }] })] }),
      ctx,
    );
    expect(failed).toContain("no transcript");
    expect(failed).toContain('data-segment="5">Reanalyse</button>');
    expect(slidesHtml(report({ slides: [slide({ edited: false })] }), ctx)).toContain("not edited in this take");
  });

  it("feedback: English headings, coverage codes labelled in English", () => {
    const h = feedbackHtml(report(), ctx);
    expect(h).toContain("<h3>Feedback</h3>");
    expect(h).toContain('<span class="coverage coverage-completa">complete</span>');
    expect(h).toContain('<span class="coverage coverage-parcial">partial</span>');
    expect(h).toContain('<span class="coverage coverage-omitida">omitted</span>');
    for (const w of ["Strengths", "Issues", "Suggestions", "Missed:", "Digressions:"]) expect(h).toContain(w);
    expect(feedbackHtml(report({ feedback_status: "pending" }), ctx)).toContain("Waiting for feedback…");
    expect(feedbackHtml(report({ feedback_status: "none" }), ctx)).toContain("Feedback is off.");
    const failed = feedbackHtml(report({ feedback_status: "failed", feedback_error: null }), ctx);
    expect(failed).toContain("Feedback unavailable.");
    expect(failed).toContain(">Try again</button>");
  });

  it("a past run-through links to its JURIX report hash", () => {
    const row = { id: 7, started_at: "2026-11-17T21:05:00", finished_at: null, status: "abandoned" as const,
      total_actual_s: 95, total_target_s: 180, slides_recorded: 3 };
    const h = sessionRowHtml(row, 6, ctx);
    expect(h).toContain('href="#jurix-rehearsal-report=pitch-1:7"');
    expect(h).toContain("17 Nov 21:05 · abandoned · 3/6 blocks · 1:35 of 3:00");
  });
});

describe("English player", () => {
  it("plays the script's segments with English labels", () => {
    const items = buildPlaylist(report(), ctx);
    expect(items[0].url).toBe("/api/jurix/rehearsal/pitch-1/sessions/4/segments/11/audio");
    expect(playerLabel(items, 1, 0, ctx)).toBe("Playing S1 — Opening · part 2 · 0:04 / 0:06");
    expect(playerLabel([], 0, 0, ctx)).toBe("No audio recorded in this take.");
    expect(playerHtml(ctx)).toContain('aria-label="Play the take">▶ Play the take</button>');
  });
});

describe("English script review", () => {
  const script = { title: "Pitch", slides: [{ n: 2, title: "Data", target_s: 65, text: "One.", word_count: 1 }], checkpoints: [], total_target_s: 65 };
  it("links back to the script's run-through and downloads its script", () => {
    const h = headerHtml(script, ctx);
    expect(h).toContain('<a href="#jurix-rehearsal=pitch-1">← Timed rehearsal</a>');
    expect(h).toContain("Pitch · 1 block · 1:05");
    expect(h).toContain('href="/api/jurix/rehearsal/pitch-1/script/download"');
    expect(scriptRowHtml(script.slides[0], false, ctx)).toContain('<span class="script-words">1</span> words');
    expect(savedAt(new Date(2026, 10, 17, 9, 5), ctx)).toBe("✓ saved 09:05");
  });
  it("refuses in English", () => {
    expect(decideSave("x\n## y", "One.", ctx)).toEqual({
      kind: "refused",
      message: "the text cannot have a line starting with '## ' or a line '---'",
    });
    expect(decideSave("  ", "One.", ctx)).toEqual({ kind: "refused", message: "The text cannot be empty." });
  });
});
