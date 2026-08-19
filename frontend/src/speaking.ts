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

/** Pause timeline: full-width track; pauses >= threshold coloured by clause location. */
function timelineHtml(r: SpeakingResult): string {
  const total = r.duration_ms;
  const locationOf = (iv: { start_ms: number; end_ms: number }): string | null => {
    const mid = (iv.start_ms + iv.end_ms) / 2;
    const p = r.pause_locations.find((x) => x.start_ms <= mid && mid <= x.end_ms);
    return p ? p.location : null;
  };
  const segs = r.intervals
    .map((iv) => {
      const left = (iv.start_ms / total) * 100;
      const width = ((iv.end_ms - iv.start_ms) / total) * 100;
      let cls = "tl-gap";
      let extra = "";
      if (iv.kind === "speech") {
        cls = "tl-speech";
      } else if (iv.end_ms - iv.start_ms >= r.threshold_ms) {
        const loc = locationOf(iv);
        cls =
          loc === "mid_clause" ? "tl-mid" : loc === "end_clause" ? "tl-end" : "tl-edge";
        extra = loc ? ` (${loc.replace("_", "-")})` : "";
      }
      const title = `${iv.kind} ${iv.start_ms}–${iv.end_ms} ms${extra}`;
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
      <span class="tl-key tl-mid"></span> mid-clause pause
      <span class="tl-key tl-end"></span> clause-boundary pause
      <span class="tl-key tl-edge"></span> edge silence
      <span class="tl-key tl-gap"></span> sub-threshold gap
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
    <h3>Breakdown — pause location
        <small title="${r.breakdown.caveat}">(heuristic ⓘ)</small></h3>
    <table>
      <tr><td>Mid-clause pauses</td>
          <td><strong>${r.breakdown.mid_clause_pause_count}</strong>
              (${r.breakdown.mid_clause_pause_rate_per_min.toFixed(1)}/min)
              — formulation breakdown signal</td></tr>
      <tr><td>Clause-boundary pauses</td>
          <td><strong>${r.breakdown.end_clause_pause_count}</strong>
              (${r.breakdown.end_clause_pause_rate_per_min.toFixed(1)}/min)
              — native-like</td></tr>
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
