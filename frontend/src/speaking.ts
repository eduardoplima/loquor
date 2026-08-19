import { audioUrl, type RepairMetric, type SpeakingResult } from "./api";

function repairRow(name: string, m: RepairMetric): string {
  const badge = `<span class="conf conf-${m.confidence}" title="${m.caveat}">${m.confidence}</span>`;
  const acoustic = m.acoustic_candidates
    ? ` <small title="phonation with no aligned word — possible dropped fillers">
        (+${m.acoustic_candidates.count} acoustic candidates,
        ${m.acoustic_candidates.total_ms} ms)</small>`
    : "";
  return `<tr><td>${name}</td>
    <td>${m.count} (${m.per_minute.toFixed(1)}/min)${acoustic}</td>
    <td>${badge}</td></tr>`;
}

/** Pause timeline: full-width track, speech vs silence; pauses >= threshold flagged.
 *  Clause-boundary colouring arrives with M5; until then all pauses share one colour. */
function timelineHtml(r: SpeakingResult): string {
  const total = r.duration_ms;
  const segs = r.intervals
    .map((iv) => {
      const left = (iv.start_ms / total) * 100;
      const width = ((iv.end_ms - iv.start_ms) / total) * 100;
      const isPause = iv.kind === "silence" && iv.end_ms - iv.start_ms >= r.threshold_ms;
      const cls = iv.kind === "speech" ? "tl-speech" : isPause ? "tl-pause" : "tl-gap";
      const title = `${iv.kind} ${iv.start_ms}–${iv.end_ms} ms`;
      return `<span class="${cls}" style="left:${left}%;width:${width}%" title="${title}"></span>`;
    })
    .join("");
  return `<div class="timeline">${segs}</div>`;
}

export function renderSpeaking(container: HTMLElement, r: SpeakingResult): void {
  const fmt = (v: number | null, d = 2) => (v === null ? "—" : v.toFixed(d));
  const m = r.metrics;
  const fallbackNote =
    r.syllable_fallback_rate > 0
      ? ` <small>(${(r.syllable_fallback_rate * 100).toFixed(0)}% of words used the
         rule-based syllable fallback)</small>`
      : "";
  container.innerHTML = `
    <h2>Speaking — ${r.prompt?.title ?? "no prompt"}</h2>
    <p><button id="play-speaking">▶ play</button></p>
    ${timelineHtml(r)}
    <p class="legend">
      <span class="tl-key tl-speech"></span> speech
      <span class="tl-key tl-pause"></span> pause ≥ ${r.threshold_ms} ms
      <span class="tl-key tl-gap"></span> sub-threshold gap
      — clause-boundary colouring lands with clause analysis (M5)
    </p>
    <p class="transcript">${r.transcript || "<em>no speech recognised</em>"}</p>
    <h3>Utterance fluency (speed)${fallbackNote}</h3>
    <table>
      <tr><td>Speech rate</td><td>${fmt(m.speech_rate)} syll/s</td></tr>
      <tr><td>Articulation rate (text syllables)</td>
          <td>${fmt(m.articulation_rate_text)} syll/s</td></tr>
      <tr><td>Articulation rate (acoustic nuclei)</td>
          <td>${fmt(m.articulation_rate_acoustic)} syll/s</td></tr>
      <tr><td>Phonation time ratio</td><td>${fmt(m.phonation_time_ratio)}</td></tr>
      <tr><td>Mean length of run</td><td>${fmt(m.mean_length_of_run)} syllables</td></tr>
      <tr><td>Pauses</td><td>${r.pause_stats.count}
          (${fmt(r.pause_stats.per_minute, 1)}/min, mean ${fmt(r.pause_stats.mean_ms, 0)} ms)</td></tr>
    </table>
    <h3>Repair <small>(hover a confidence badge for its caveat)</small></h3>
    <table>
      ${repairRow("Filled pauses (um/uh)", r.repair.filled_pauses)}
      ${repairRow("Repetitions", r.repair.repetitions)}
      ${repairRow("False starts", r.repair.false_starts)}
    </table>`;

  const audio = new Audio(audioUrl(r.recording_id));
  container
    .querySelector<HTMLButtonElement>("#play-speaking")!
    .addEventListener("click", () => void audio.play());
}
