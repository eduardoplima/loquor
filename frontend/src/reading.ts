import { audioUrl, type AnalysisResult, type ReadingResult, type ReadingWord } from "./api";

function confidenceClass(w: ReadingWord): string {
  if (w.op === "skip") return "w-skip";
  if (w.op === "insert") return "w-insert";
  if (w.op === "substitute") return "w-substitute";
  if (w.confidence === null) return "w-match";
  if (w.confidence >= 0.7) return "w-match";
  if (w.confidence >= 0.4) return "w-suspect";
  return "w-bad";
}

/** Pauses (>= threshold) that fall between two word timings get a gap marker. */
function gapAfter(w: ReadingWord, next: ReadingWord | undefined, a: AnalysisResult): number {
  if (!next || w.end_ms === null || next.start_ms === null) return 0;
  const threshold = a.threshold_ms;
  let total = 0;
  for (const iv of a.intervals) {
    if (
      iv.kind === "silence" &&
      iv.end_ms - iv.start_ms >= threshold &&
      iv.start_ms >= w.end_ms - 50 &&
      iv.end_ms <= next.start_ms + 50
    ) {
      total += iv.end_ms - iv.start_ms;
    }
  }
  return total;
}

export function renderReading(
  container: HTMLElement,
  reading: ReadingResult,
  analysis: AnalysisResult,
): void {
  const s = reading.summary;
  const fmt = (v: number | null, d = 1) => (v === null ? "—" : v.toFixed(d));
  const wordsHtml = reading.words
    .map((w, i) => {
      const text = w.op === "insert" ? `⟨${w.spoken_word}⟩` : (w.ref_word ?? "");
      const title =
        w.op === "substitute" ? `heard: ${w.spoken_word}` : `confidence: ${fmt(w.confidence, 2)}`;
      const attrs =
        w.start_ms !== null && w.end_ms !== null
          ? ` data-start="${w.start_ms}" data-end="${w.end_ms}"`
          : "";
      const gap = gapAfter(w, reading.words[i + 1], analysis);
      const gapHtml = gap > 0 ? `<span class="gap" title="${gap} ms pause">·${gap}ms·</span>` : "";
      return `<span class="w ${confidenceClass(w)}" title="${title}"${attrs}>${text}</span>${gapHtml}`;
    })
    .join(" ");

  container.innerHTML = `
    <h2>Reading — ${reading.reference?.title ?? ""}</h2>
    <p class="summary-strip">
      accuracy <strong>${(s.accuracy * 100).toFixed(0)}%</strong> ·
      articulation <strong>${fmt(s.articulation_rate_acoustic)} syll/s</strong> ·
      hesitation <strong>${(s.hesitation_ms / 1000).toFixed(1)} s</strong>
      <button id="karaoke">▶ play with highlight</button>
    </p>
    <p class="passage">${wordsHtml}</p>
    <p class="legend">
      <span class="w w-match">read</span> <span class="w w-suspect">unclear</span>
      <span class="w w-bad">poor match</span> <span class="w w-substitute">substituted</span>
      <span class="w w-skip">skipped</span> <span class="w w-insert">⟨inserted⟩</span>
      — click a word to hear it
    </p>`;

  const audio = new Audio(audioUrl(reading.recording_id));
  let stopAt: number | null = null;
  audio.addEventListener("timeupdate", () => {
    if (stopAt !== null && audio.currentTime >= stopAt) {
      audio.pause();
      stopAt = null;
      return;
    }
    const ms = audio.currentTime * 1000;
    for (const el of container.querySelectorAll<HTMLElement>(".w[data-start]")) {
      const active =
        stopAt === null && ms >= Number(el.dataset.start) && ms < Number(el.dataset.end);
      el.classList.toggle("w-active", active);
    }
  });
  audio.addEventListener("ended", () => {
    for (const el of container.querySelectorAll(".w-active")) el.classList.remove("w-active");
  });

  for (const el of container.querySelectorAll<HTMLElement>(".w[data-start]")) {
    el.addEventListener("click", () => {
      audio.currentTime = Number(el.dataset.start) / 1000;
      stopAt = (Number(el.dataset.end) + 60) / 1000;
      void audio.play();
    });
  }
  container.querySelector<HTMLButtonElement>("#karaoke")!.addEventListener("click", () => {
    stopAt = null;
    audio.currentTime = 0;
    void audio.play();
  });
}
