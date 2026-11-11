import { describe, expect, it } from "vitest";
import type { RehearsalReport, SlideReport } from "./rehearsalApi";
import { buildPlaylist, firstIndexOfSlide, playerHtml, playerLabel } from "./rehearsalPlayer";

const pauses = { count: 0, total_ms: 0, mean_ms: null, max_ms: null, per_minute: 0, histogram: [] };

function slide(n: number, title: string, segments: SlideReport["segments"]): SlideReport {
  return {
    title,
    transcript: null,
    text_before: "",
    text_after: "",
    edited: false,
    edits: [],
    analysis_status: segments.length ? "done" : "none",
    segments,
    timeline: [],
    metrics: {
      n, target_s: 30, actual_s: 0, delta_s: 0, words_scripted: 0, words_spoken: 0,
      wpm_total: null, wpm_speaking: null, spoken_ratio: null, phonation_ratio: null,
      articulation_nuclei_per_s: null, speech_rate_nuclei_per_s: null, mean_run_nuclei: null,
      runs: 0, nuclei: 0, pauses, long_pauses: [], leading_silence_ms: 0, trailing_silence_ms: 0,
      skipped: false, analysed: false, recorded: segments.length > 0, speech_ms: 0, window_ms: 0,
    },
  };
}

const report: RehearsalReport = {
  session_id: 9, started_at: "2026-11-11T10:00:00", finished_at: null, status: "finished",
  threshold_ms: 250, analysis_pending: 0, slides_edited: 0,
  slides: [
    slide(1, "Abertura", [{ id: 11, part: 1, analysis_status: "done", duration_ms: 4000 }]),
    slide(2, "Método", []),
    slide(3, "Conclusão", [
      { id: 31, part: 1, analysis_status: "done", duration_ms: 3000 },
      { id: 32, part: 2, analysis_status: "failed", duration_ms: 2000 },
    ]),
  ],
  checkpoints: [],
  totals: {
    target_s: 90, actual_s: 9, delta_s: -81, words_scripted: 0, words_spoken: 0, wpm_total: null,
    phonation_ratio: null, speech_rate_nuclei_per_s: null, mean_run_nuclei: null, runs: 0, pauses,
    crutch_words: {}, crutch_caveat: "",
  },
  feedback_status: "none", feedback: null, feedback_error: null, feedback_model: null,
};

describe("buildPlaylist", () => {
  it("lists every recorded segment in slide/part order with cumulative offsets", () => {
    const items = buildPlaylist(report);
    expect(items.map((i) => [i.segment_id, i.slide_n, i.part, i.offset_ms])).toEqual([
      [11, 1, 1, 0],
      [31, 3, 1, 4000],
      [32, 3, 2, 7000],
    ]);
    expect(items[0].url).toBe("/api/rehearsal/sessions/9/segments/11/audio");
  });
  it("finds a slide's first item", () => {
    const items = buildPlaylist(report);
    expect(firstIndexOfSlide(items, 3)).toBe(1);
    expect(firstIndexOfSlide(items, 2)).toBe(-1);
  });
});

describe("playerLabel", () => {
  it("names the slide and part with the take-wide clock", () => {
    const items = buildPlaylist(report);
    expect(playerLabel(items, 2, 500)).toBe("Tocando S3 — Conclusão · parte 2 · 0:08 / 0:09");
    expect(playerLabel(items, 0, 0)).toBe("Tocando S1 — Abertura · 0:00 / 0:09");
    expect(playerLabel([], 0, 0)).toBe("Sem áudio gravado nesta tomada.");
  });
  it("escapes nothing itself: the label is set as text", () => {
    const items = buildPlaylist({ ...report, slides: [slide(1, "<b>", [{ id: 1, part: 1, analysis_status: "done", duration_ms: 1000 }])] });
    expect(playerLabel(items, 0, 0)).toBe("Tocando S1 — <b> · 0:00 / 0:01");
  });
});

describe("playerHtml", () => {
  it("is one row: a button, a status label and an audio element", () => {
    expect(playerHtml()).toBe(
      '<div class="rehearsal-player"><button type="button" class="rehearsal-play" aria-label="Tocar o ensaio">▶ Tocar o ensaio</button><span class="rehearsal-player-label" role="status"></span><audio class="rehearsal-audio" controls preload="none"></audio></div>',
    );
  });
});
