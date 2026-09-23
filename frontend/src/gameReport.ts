/** The after-play report: the script, the pooled metrics, and each turn's timeline.
 * Dialogue metrics are pooled over the session and shown on their own; nothing here is
 * shared with the drill views' axes. */

import type { DialogueMetrics, GameReport, GameView } from "./gameApi";
import { t } from "./i18n";
import { timelineHtml } from "./speaking";
import { escapeHtml } from "./ui";
import { playAudio } from "./wordPlayback";

const OUTCOMES: Record<GameView["game_status"], string> = {
  ongoing: "In progress",
  resolved: "You reached your goal",
  failed: "The goal slipped away",
  turn_cap: "Out of turns",
  abandoned: "Scene ended early",
};

const fmt = (v: number | null | undefined, digits = 2): string =>
  v === null || v === undefined ? "—" : v.toFixed(digits);

function metricsHtml(m: DialogueMetrics, caveat: string | null): string {
  if (m.turn_count === 0)
    return `<p class="game-note">${t("No analysed turns yet.")}</p>`;
  const seconds = (m.total_window_ms / 1000).toFixed(0);
  const lowData = m.low_data
    ? `<p class="caveat">${t("Little speech in this scene")} (${seconds} s, ${m.total_syllables} ${t("syllables")}): ${t("these figures are indicative only and this scene is shown hollow in trends.")}</p>`
    : "";
  const languageNote = caveat ? `<p class="caveat">${escapeHtml(t(caveat))}</p>` : "";
  const fallback =
    m.syllable_fallback_rate !== null && m.syllable_fallback_rate > 0
      ? ` <small>(${(m.syllable_fallback_rate * 100).toFixed(0)}% ${t("of words used the rule-based syllable fallback")})</small>`
      : "";
  const short = m.short_turn_count
    ? ` <small>(${m.short_turn_count} ${t("very short turns left out")})</small>`
    : "";
  const latency = m.latency;
  return `
    <div class="summary-strip">
      <div class="metric"><span>${t("Response latency")}</span><strong>${fmt(latency.median_ms === null ? null : latency.median_ms / 1000, 1)}</strong> <small>s ${t("median")}</small></div>
      <div class="metric"><span>${t("Speech rate")}</span><strong>${fmt(m.speech_rate, 1)}</strong> <small>syll/s</small></div>
      <div class="metric"><span>${t("Time speaking")}</span><strong>${fmt(m.phonation_time_ratio === null ? null : m.phonation_time_ratio * 100, 0)}%</strong></div>
      <div class="metric"><span>${t("Mean run")}</span><strong>${fmt(m.mean_length_of_run, 1)}</strong> <small>${t("syllables")}</small></div>
    </div>
    ${lowData}${languageNote}
    <h3>${t("Response latency")} <small title="${escapeHtml(t(latency.caveat))}">${t("(ⓘ)")}</small></h3>
    <table>
      <tr><td>${t("Median / mean")}</td><td>${fmt(latency.median_ms, 0)} / ${fmt(latency.mean_ms, 0)} ms</td></tr>
      <tr><td>${t("Turns measured")}</td><td>${latency.measured} (${latency.flagged} ${t("excluded: replayed or mis-timed")})</td></tr>
    </table>
    <p class="caveat">${escapeHtml(t(latency.caveat))}</p>
    <h3>${t("Utterance fluency (speed), pooled over")} ${m.turn_count} ${t("turns")}${fallback}</h3>
    <table>
      <tr><td>${t("Speech rate")}</td><td>${fmt(m.speech_rate)} syll/s</td></tr>
      <tr><td>${t("Articulation rate (text syllables)")}</td><td>${fmt(m.articulation_rate_text)} syll/s</td></tr>
      <tr><td>${t("Articulation rate (acoustic nuclei)")}</td><td>${fmt(m.articulation_rate_acoustic)} syll/s</td></tr>
      <tr><td>${t("Phonation time ratio")}</td><td>${fmt(m.phonation_time_ratio)}</td></tr>
      <tr><td>${t("Mean length of run")}</td><td>${fmt(m.mean_length_of_run)} ${t("syllables")}${short}</td></tr>
      <tr><td>${t("Pauses")}</td><td>${m.pause_count} (${fmt(m.pauses_per_minute, 1)}/min, ${t("mean")} ${fmt(m.mean_pause_ms, 0)} ms)</td></tr>
    </table>
    <h3>${t("Breakdown — pause location")}</h3>
    <table>
      <tr><td>${t("Mid-clause pauses")}</td><td><strong>${m.mid_clause_pauses}</strong> (${fmt(m.mid_clause_pauses_per_minute, 1)}/min) — ${t("formulation breakdown signal")}</td></tr>
      <tr><td>${t("Clause-boundary pauses")}</td><td><strong>${m.end_clause_pauses}</strong> (${fmt(m.end_clause_pauses_per_minute, 1)}/min) — ${t("native-like")}</td></tr>
    </table>
    <h3>${t("Repair")} <small>${t("(estimated from the transcript)")}</small></h3>
    <table>
      <tr><td>${t("Filled pauses (um/uh)")}</td><td>${m.filled_pauses}</td></tr>
      <tr><td>${t("Repetitions")}</td><td>${m.repetitions}</td></tr>
      <tr><td>${t("False starts")}</td><td>${m.false_starts}</td></tr>
    </table>`;
}

function latencyBadge(line: { latency?: { latency_ms: number | null; flags: string[] } }): string {
  const l = line.latency;
  if (!l) return "";
  const flags = l.flags.length ? ` (${l.flags.map((f) => t(f)).join(", ")})` : "";
  const value = l.latency_ms === null ? "—" : `${(l.latency_ms / 1000).toFixed(1)} s`;
  return `<span class="latency" title="${escapeHtml(t("Response latency: from the end of the last line to your first word."))}">${t("answered in")} ${value}${flags}</span>`;
}

export function renderGameReport(container: HTMLElement, report: GameReport): void {
  const play = (url: string) =>
    `<button type="button" class="line-play" data-audio="${escapeHtml(url)}" aria-label="${t("Play")}">▶</button>`;
  const lines = report.script
    .map((line) => {
      if (line.kind === "gm")
        return line.segments
          .map(
            (s) =>
              `<li class="line line-gm"><span class="who">${escapeHtml(s.name ?? t("Narrator"))}</span>` +
              `<span class="said">${escapeHtml(s.text)}</span>${play(s.audio_url)}</li>`,
          )
          .join("");
      const heard =
        line.outcome === "no_speech"
          ? `<em>${t("(nothing heard)")}</em>`
          : escapeHtml(line.text ?? "");
      const timeline =
        line.intervals && line.duration_ms
          ? timelineHtml({
              duration_ms: line.duration_ms,
              threshold_ms: report.threshold_ms,
              intervals: line.intervals,
              pause_locations: line.pause_locations ?? [],
            })
          : "";
      return (
        `<li class="line line-player"><span class="who">${t("You")}</span>` +
        `<span class="said">${heard} <span class="analysis analysis-${line.analysis_status}" ` +
        `title="${escapeHtml(line.analysis_error ?? "")}">${t(`analysis ${line.analysis_status}`)}</span>` +
        ` ${latencyBadge(line)}${timeline}</span>${play(line.audio_url)}</li>`
      );
    })
    .join("");
  const a = report.analysis;
  container.innerHTML = `
    <h2>${escapeHtml(report.scenario.title)} <small>${t(OUTCOMES[report.game_status])}</small></h2>
    <p class="game-note">${t("Your goal")}: ${escapeHtml(report.scenario.goal)}</p>
    <p class="game-note" id="game-analysis-summary">${t("Turns analysed")}: ${a.done} ·
      ${t("pending")}: ${a.pending} · ${t("failed")}: ${a.failed}
      ${report.partial ? `— ${t("still working, this updates by itself.")}` : ""}</p>
    <section class="game-metrics" aria-label="${t("Dialogue metrics")}">${metricsHtml(report.metrics, report.language_caveat)}</section>
    <h3>${t("The script")}</h3>
    <p class="legend">
      <span class="tl-key tl-speech"></span> ${t("speech")}
      <span class="tl-key tl-mid"></span> ${t("mid-clause pause")}
      <span class="tl-key tl-end"></span> ${t("clause-boundary pause")}
      <span class="tl-key tl-edge"></span> ${t("edge silence")}
    </p>
    <ol class="script">${lines}</ol>`;
  for (const button of container.querySelectorAll<HTMLButtonElement>("[data-audio]"))
    button.addEventListener("click", () => playAudio(new Audio(button.dataset.audio)));
}
