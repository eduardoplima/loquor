import { afterEach, expect, it, vi } from "vitest";
import { t } from "./i18n";
import { renderSpeaking, renderPronunciation } from "./speaking";
import { renderTrends } from "./trends";
import type { PronunciationResult, SpeakingResult } from "./api";

afterEach(() => vi.unstubAllGlobals());

const repair = { count: 0, per_minute: 0, confidence: "medium" as const, caveat: "Estimated from transcription." };
const speaking: SpeakingResult = {
  recording_id: 7, prompt: { title: "Speech rate", body: "My own text" },
  transcript: "Speech rate", words: [], duration_ms: 1000, threshold_ms: 250,
  metrics: { speech_rate: 2, articulation_rate_text: 2, articulation_rate_acoustic: 2, phonation_time_ratio: 0.8, mean_length_of_run: 4 },
  repair: { filled_pauses: repair, repetitions: repair, false_starts: repair },
  pause_locations: [], intervals: [], syllable_fallback_rate: 0.1,
  breakdown: { mid_clause_pause_count: 0, end_clause_pause_count: 0, mid_clause_pause_rate_per_min: 0, end_clause_pause_rate_per_min: 0, caveat: "Estimated from transcription." },
  pause_stats: { count: 0, per_minute: 0, total_ms: 0, mean_ms: null, max_ms: null, histogram: [] },
};
const pronunciation: PronunciationResult = {
  model_version: "test", target_accent: "fr-FR", calibration: "experimental",
  transcript: "ami", caveat: "", score_kind: "phoneme_similarity",
  words: [{ position: 0, word: "ami", status: "not_assessed", reason: "No usable audio signal.", score: null, start_ms: null, end_ms: null, phones: [], playback_start_ms: 10, playback_end_ms: 100 }],
};

function container(): HTMLElement {
  return { innerHTML: "", addEventListener: vi.fn(), querySelectorAll: () => [], querySelector: () => ({ addEventListener: vi.fn() }) } as unknown as HTMLElement;
}

it("translates analysis copy while preserving user content and section order", () => {
  vi.stubGlobal("document", { documentElement: { lang: "fr" } });
  vi.stubGlobal("Audio", class {});
  const output = container();
  renderSpeaking(output, speaking, "fr");
  expect(output.innerHTML).toContain("Comparaison des phonèmes");
  expect(output.innerHTML.indexOf('class="pronunciation-section"')).toBeLessThan(output.innerHTML.indexOf("Fluidité de la parole"));
  expect(output.innerHTML).toContain('<p class="transcript">Speech rate</p>');
  expect(output.innerHTML).toContain("Expression orale — Speech rate");
  expect(output.innerHTML).toContain("Estimation à partir de la transcription.");
  expect(output.innerHTML).not.toContain("Utterance fluency");
  document.documentElement.lang = "en";
  renderSpeaking(output, speaking, "fr");
  expect(output.innerHTML).toContain("Phoneme comparison");
  expect(output.innerHTML).toContain("Utterance fluency");
  expect(output.innerHTML).not.toContain("Fluidité");
});

it("groups word buttons vertically and translates saved assessment reasons", () => {
  vi.stubGlobal("document", { documentElement: { lang: "fr" } });
  const output = container();
  renderPronunciation(output, pronunciation, 7);
  expect(output.innerHTML).toMatch(/class="word-playback-buttons">[\s\S]*Écouter le modèle<\/button>\s*<button[\s\S]*Écouter ma voix<\/button><\/div>/);
  expect(output.innerHTML).toContain("Aucun signal audio exploitable.");
  document.documentElement.lang = "en";
  renderPronunciation(output, pronunciation, 7);
  expect(output.innerHTML).toContain("Listen to my voice");
  expect(output.innerHTML).toContain("No usable audio signal.");
  expect(output.innerHTML).not.toContain("Écouter");
});

it("translates trend labels and empty states", () => {
  vi.stubGlobal("document", { documentElement: { lang: "fr" } });
  const output = container();
  renderTrends(output, { mode: "spontaneous", threshold_ms: null, series: {} });
  expect(output.innerHTML).toContain("Votre progression commence");
  renderTrends(output, { mode: "spontaneous", threshold_ms: null, series: { speech_rate: [{ recording_id: 7, created_at: "2026-09-08", value: 2 }] } });
  expect(output.innerHTML).toContain("Débit de parole (syll/s)");
});

it("supports API caveats in either source language", () => {
  expect(t("No usable audio signal.", "fr")).toBe("Aucun signal audio exploitable.");
  expect(t("Aucun signal audio exploitable.", "en")).toBe("No usable audio signal.");
  expect(t("Transcript contains unsupported dictionary words: xyz", "fr")).toBe("La transcription contient des mots absents du dictionnaire : xyz");
});
