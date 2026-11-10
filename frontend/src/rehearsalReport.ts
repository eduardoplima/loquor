/** The rehearsal report: cadence against the script's clock, per-slide pacing and timelines,
 * and the discourse feedback. Portuguese copy lives here, never in i18n.ts. Rehearsal numbers
 * stand on their own axis: read-aloud-ish delivery of a known script, not formulation. */

import type { RehearsalReport, SlideReport } from "./rehearsalApi";
import { timelineHtml } from "./speaking";
import { escapeHtml } from "./ui";

const CALIBRATION_WPM = 120;
const OFF_PLAN_S = 60;

export function formatClock(seconds: number): string {
  const s = Math.round(Math.abs(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function formatDelta(seconds: number): string {
  const body = formatClock(seconds);
  if (Math.round(seconds) === 0) return body;
  return `${seconds < 0 ? "−" : "+"}${body}`;
}

const num = (v: number | null, digits = 0): string =>
  v === null ? "—" : v.toFixed(digits).replace(".", ",");
const pct = (v: number | null): string => (v === null ? "—" : `${Math.round(v * 100)} %`);

export function totalsHtml(report: RehearsalReport): string {
  const t = report.totals;
  const crutch = Object.entries(t.crutch_words);
  const crutchHtml = crutch.length
    ? `<p class="muted">Muletas: ${escapeHtml(crutch.map(([w, n]) => `${w} ×${n}`).join(", "))}<br><small>${escapeHtml(t.crutch_caveat)}</small></p>`
    : "";
  return `<div class="summary-strip">
    <div class="metric"><span>Tempo</span><strong>${formatClock(t.actual_s)} de ${formatClock(t.target_s)} (${formatDelta(t.delta_s)})</strong></div>
    <div class="metric"><span>Ritmo</span><strong>ritmo ${num(t.wpm_total)} ppm, alvo ${CALIBRATION_WPM}</strong></div>
    <div class="metric"><span>Fonação</span><strong>fonação ${pct(t.phonation_ratio)}</strong></div>
    <div class="metric"><span>Palavras</span><strong>${t.words_spoken}/${t.words_scripted}</strong> <small>ditas/roteiro</small></div>
    <div class="metric"><span>Pausas</span><strong>${t.pauses.count}</strong> <small>(${num(t.pauses.per_minute, 1)}/min)</small></div>
  </div>${crutchHtml}`;
}

export function checkpointsHtml(report: RehearsalReport): string {
  if (!report.checkpoints.length) return "";
  const rows = report.checkpoints
    .map((c) => {
      const cls = c.delta_s > OFF_PLAN_S ? ' class="late"' : c.delta_s < -OFF_PLAN_S ? ' class="early"' : "";
      return `<tr${cls}><td>S${c.slide_n}</td><td>${formatClock(c.planned_s)}</td><td>${formatClock(c.actual_s)}</td><td>${formatDelta(c.delta_s)}</td></tr>`;
    })
    .join("");
  return `<h3>Checkpoints</h3><table class="checkpoints">
    <thead><tr><th>Slide</th><th>Planejado</th><th>Real</th><th>Desvio</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

function statusText(s: SlideReport): string {
  if (s.metrics.skipped) return "pulado";
  if (s.analysis_status === "failed") return "sem transcrição";
  if (s.analysis_status === "pending" || s.analysis_status === "running") return "analisando…";
  return "";
}

function offset(ms: number): string {
  return formatClock(ms / 1000);
}

function slideRow(s: SlideReport, thresholdMs: number): string {
  const m = s.metrics;
  const duration = s.timeline.reduce((max, iv) => Math.max(max, iv.end_ms), 0);
  const timeline = s.timeline.length
    ? timelineHtml({ duration_ms: duration, threshold_ms: thresholdMs, intervals: s.timeline, pause_locations: [] })
    : "";
  const transition = (m.leading_silence_ms + m.trailing_silence_ms) / 1000;
  const longPauses = m.long_pauses.length
    ? `<tr class="long-pauses"><td></td><td colspan="8">Pausas longas: ${m.long_pauses
        .map((p) => `${offset(p.start_ms)}–${offset(p.end_ms)}`)
        .join(", ")}</td></tr>`
    : "";
  const transcript = s.transcript
    ? `<tr class="transcript"><td></td><td colspan="8"><details><summary>Transcrição</summary><p>${escapeHtml(s.transcript)}</p></details></td></tr>`
    : "";
  return `<tr>
    <td>S${m.n}</td><td>${escapeHtml(s.title)}</td>
    <td>${formatClock(m.actual_s)} / ${formatClock(m.target_s)}</td><td>${formatDelta(m.delta_s)}</td>
    <td>${num(m.wpm_total)}</td>
    <td>${m.pauses.count}${m.pauses.max_ms === null ? "" : ` (máx ${num(m.pauses.max_ms / 1000, 1)} s)`}</td>
    <td>${num(transition, 1)} s</td>
    <td class="tl-cell">${timeline}</td>
    <td>${statusText(s)}</td></tr>${longPauses}${transcript}`;
}

export function slidesHtml(report: RehearsalReport): string {
  if (!report.slides.length) return "";
  return `<h3>Slides</h3><table class="slides">
    <thead><tr><th>#</th><th>Título</th><th>Real / planejado</th><th>Desvio</th><th>ppm</th><th>Pausas</th><th>Silêncio de transição</th><th>Linha do tempo</th><th></th></tr></thead>
    <tbody>${report.slides.map((s) => slideRow(s, report.threshold_ms)).join("")}</tbody></table>`;
}

const list = (items: string[], cls = ""): string =>
  items.length ? `<ul${cls ? ` class="${cls}"` : ""}>${items.map((i) => `<li>${escapeHtml(i)}</li>`).join("")}</ul>` : "";

export function feedbackHtml(report: RehearsalReport): string {
  const head = "<h3>Parecer</h3>";
  switch (report.feedback_status) {
    case "pending":
      return `${head}<p class="muted">Aguardando parecer…</p>`;
    case "unavailable":
    case "failed":
      return `${head}<p class="caveat">${escapeHtml(report.feedback_error ?? "Parecer indisponível.")}</p>
        <button id="rehearsal-feedback-retry" type="button">Tentar de novo</button>`;
    case "none":
      return `${head}<p class="muted">Parecer desativado.</p>`;
    case "done": {
      const f = report.feedback;
      if (!f) return `${head}<p class="muted">Parecer desativado.</p>`;
      const slides = f.slides
        .map(
          (s) => `<div class="fb-slide"><strong>S${s.n}</strong>
            <span class="coverage coverage-${s.coverage}">${s.coverage}</span>
            ${s.missed_points.length ? `<small>Faltou:</small>${list(s.missed_points, "small")}` : ""}
            ${s.digressions.length ? `<small>Digressões:</small>${list(s.digressions, "small")}` : ""}
            <p>${escapeHtml(s.note)}</p></div>`,
        )
        .join("");
      return `${head}<h4>Pontos fortes</h4>${list(f.overall.strengths)}
        <h4>Problemas</h4>${list(f.overall.issues)}
        <h4>Sugestões</h4>${list(f.overall.suggestions)}${slides}`;
    }
  }
}

export function renderRehearsalReport(
  container: HTMLElement,
  report: RehearsalReport,
  actions: { retryFeedback: () => void },
): void {
  container.innerHTML = [totalsHtml(report), checkpointsHtml(report), slidesHtml(report), feedbackHtml(report)].join("");
  container.querySelector("#rehearsal-feedback-retry")?.addEventListener("click", actions.retryFeedback);
}
