/** The rehearsal report: cadence against the script's clock, per-slide pacing and timelines,
 * and the discourse feedback. Portuguese copy lives here, never in i18n.ts. Rehearsal numbers
 * stand on their own axis: read-aloud-ish delivery of a known script, not formulation. */

import type { RehearsalReport, RehearsalSummary, SlideReport } from "./rehearsalApi";
import { DOWNLOAD_URL } from "./rehearsalApi";
import type { PlayerHandle } from "./rehearsalPlayer";
import { attachPlayer, buildPlaylist, playerHtml } from "./rehearsalPlayer";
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
  const n = report.slides_edited;
  const editedText =
    n === 0 ? "Nenhum slide editado nesta tomada" : n === 1 ? "1 slide editado nesta tomada" : `${n} slides editados nesta tomada`;
  return `<div class="summary-strip">
    <div class="metric"><span>Tempo</span><strong>${formatClock(t.actual_s)} de ${formatClock(t.target_s)} (${formatDelta(t.delta_s)})</strong></div>
    <div class="metric"><span>Ritmo</span><strong>ritmo ${num(t.wpm_total)} ppm, alvo ${CALIBRATION_WPM}</strong></div>
    <div class="metric"><span>Fonação</span><strong>fonação ${pct(t.phonation_ratio)}</strong></div>
    <div class="metric"><span>Palavras</span><strong>${t.words_spoken}/${t.words_scripted}</strong> <small>ditas/roteiro</small></div>
    <div class="metric"><span>Pausas</span><strong>${t.pauses.count}</strong> <small>(${num(t.pauses.per_minute, 1)}/min)</small></div>
    <div class="metric"><span>Núcleos/s</span><strong>${num(t.speech_rate_nuclei_per_s, 1)}</strong></div>
    <div class="metric"><span>Corrida média</span><strong>${num(t.mean_run_nuclei, 1)} núcleos</strong></div>
  </div><p class="rehearsal-edits-summary">${editedText} · <a href="${DOWNLOAD_URL}" download>Baixar roteiro atual (.md)</a></p>${crutchHtml}`;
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

/** One button per failed segment: its analysis can be queued again. */
function reanalyzeButtons(s: SlideReport): string {
  return s.segments
    .filter((seg) => seg.analysis_status === "failed")
    .map((seg) => `<button class="rehearsal-reanalyze" type="button" data-segment="${seg.id}">Reprocessar</button>`)
    .join(" ");
}

/** The slide's status; the Reprocessar buttons only where asked, so each shows once. */
function statusText(s: SlideReport, buttons = true): string {
  // No segment at all (never reached, or its upload was lost) is not the same as passing over it.
  if (s.analysis_status === "none") return "não gravado";
  if (s.metrics.skipped) return "pulado";
  if (s.analysis_status === "failed") return buttons ? `sem transcrição ${reanalyzeButtons(s)}` : "sem transcrição";
  if (s.analysis_status === "pending" || s.analysis_status === "running") return "analisando…";
  return "";
}

function offset(ms: number): string {
  return formatClock(ms / 1000);
}

/** Blank-line paragraphs, single newlines as <br>, as the rehearsal's slide view shows a script. */
function paragraphs(text: string): string {
  return text
    .split(/\n\s*\n/)
    .filter((p) => p.trim())
    .map((p) => `<p>${escapeHtml(p).replace(/\n/g, "<br>")}</p>`)
    .join("");
}

function textsRowHtml(s: SlideReport): string {
  const note = s.edited
    ? `<p class="edited-note">Editado ${s.edits.length}× (${s.edits
        .map((e) => `aos ${formatClock(e.elapsed_ms / 1000)}, parte ${e.part}`)
        .join("; ")})</p>`
    : "";
  const final = s.edited ? `${note}${paragraphs(s.text_after)}` : '<p class="muted">sem edição nesta tomada</p>';
  const spoken = s.transcript
    ? `<p class="spoken">${escapeHtml(s.transcript)}</p>`
    : `<p class="muted">${statusText(s, false) || "—"}</p>`;
  return `<tr class="texts"><td></td><td colspan="10"><div class="texts-grid"><div><h5>Antes do ensaio</h5>${paragraphs(s.text_before)}</div><div><h5>Roteiro final</h5>${final}</div><div><h5>O que você disse</h5>${spoken}</div></div></td></tr>`;
}

function slideRow(s: SlideReport, thresholdMs: number): string {
  const m = s.metrics;
  const duration = s.timeline.reduce((max, iv) => Math.max(max, iv.end_ms), 0);
  const timeline = s.timeline.length
    ? timelineHtml({ duration_ms: duration, threshold_ms: thresholdMs, intervals: s.timeline, pause_locations: [] })
    : "";
  const edges = (m.leading_silence_ms + m.trailing_silence_ms) / 1000; // this slide's own edges
  const longPauses = m.long_pauses.length
    ? `<tr class="long-pauses"><td></td><td colspan="10">Pausas longas: ${m.long_pauses
        .map((p) => `${offset(p.start_ms)}–${offset(p.end_ms)}`)
        .join(", ")}</td></tr>`
    : "";
  const play = s.segments.length
    ? ` <button class="rehearsal-play-slide" type="button" data-slide="${m.n}" aria-label="Ouvir S${m.n}">▶</button>`
    : "";
  return `<tr>
    <td>S${m.n}</td><td>${escapeHtml(s.title)}${play}</td>
    <td>${formatClock(m.actual_s)} / ${formatClock(m.target_s)}</td><td>${formatDelta(m.delta_s)}</td>
    <td>${num(m.wpm_total)}</td>
    <td>${num(m.speech_rate_nuclei_per_s, 1)}</td><td>${num(m.mean_run_nuclei, 1)}</td>
    <td>${m.pauses.count}${m.pauses.max_ms === null ? "" : ` (máx ${num(m.pauses.max_ms / 1000, 1)} s)`}</td>
    <td>${num(edges, 1)} s</td>
    <td class="tl-cell">${timeline}</td>
    <td>${statusText(s)}</td></tr>${longPauses}${textsRowHtml(s)}`;
}

export function slidesHtml(report: RehearsalReport): string {
  if (!report.slides.length) return "";
  return `<h3>Slides</h3><table class="slides">
    <thead><tr><th>#</th><th>Título</th><th>Real / planejado</th><th>Desvio</th><th>ppm</th><th>núcleos/s</th><th>corrida</th><th>Pausas</th><th>Silêncio nas bordas</th><th>Linha do tempo</th><th></th></tr></thead>
    <tbody>${report.slides.map((s) => slideRow(s, report.threshold_ms)).join("")}</tbody></table>`;
}

const list = (items: string[], cls = ""): string =>
  items.length ? `<ul${cls ? ` class="${cls}"` : ""}>${items.map((i) => `<li>${escapeHtml(i)}</li>`).join("")}</ul>` : "";

const COVERAGES = ["completa", "parcial", "omitida"];

function coverageBadge(c: string): string {
  return COVERAGES.includes(c) ? `<span class="coverage coverage-${c}">${c}</span>` : `<span class="coverage">—</span>`;
}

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
            ${coverageBadge(s.coverage)}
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

/** The take's player, between the totals and the checkpoints. */
function playerSlot(): string {
  return playerHtml();
}

/** The player on screen per report element, so a re-render of the same take keeps its
 * <audio> (and what it is playing) instead of building a new one. */
const players = new WeakMap<HTMLElement, { sessionId: number; node: HTMLElement; player: PlayerHandle }>();

/** Puts the player in place: the kept node when it is the same take, a fresh one otherwise.
 * A container that is not on the page has nothing to play. */
function mountPlayer(
  container: HTMLElement,
  report: RehearsalReport,
  kept: { node: HTMLElement; player: PlayerHandle } | undefined,
): PlayerHandle | null {
  const fresh = container.querySelector<HTMLElement>(".rehearsal-player");
  if (!fresh?.isConnected) {
    kept?.player.dispose();
    players.delete(container);
    return null;
  }
  if (kept) {
    fresh.replaceWith(kept.node);
    return kept.player;
  }
  const player = attachPlayer(fresh, buildPlaylist(report));
  players.set(container, { sessionId: report.session_id, node: fresh, player });
  return player;
}

export function renderRehearsalReport(
  container: HTMLElement,
  report: RehearsalReport,
  actions: { retryFeedback: () => void; reanalyze: (segmentId: number) => void },
): void {
  const previous = players.get(container);
  const kept = previous?.sessionId === report.session_id ? previous : undefined;
  if (previous && !kept) previous.player.dispose();
  kept?.node.remove(); // out of the way of innerHTML, put back below as it was
  container.innerHTML = [
    totalsHtml(report),
    playerSlot(),
    checkpointsHtml(report),
    slidesHtml(report),
    feedbackHtml(report),
  ].join("");
  const player = mountPlayer(container, report, kept);
  if (player) {
    for (const button of container.querySelectorAll<HTMLButtonElement>(".rehearsal-play-slide"))
      button.addEventListener("click", () => player.playSlide(Number(button.dataset.slide)));
  }
  container.querySelector("#rehearsal-feedback-retry")?.addEventListener("click", actions.retryFeedback);
  for (const button of container.querySelectorAll<HTMLButtonElement>(".rehearsal-reanalyze")) {
    button.addEventListener("click", () => {
      button.disabled = true; // one request per click; the re-render brings a fresh button
      actions.reanalyze(Number(button.dataset.segment));
    });
  }
}

/** Empties a report element; its player stops. */
export function clearRehearsalReport(container: HTMLElement): void {
  players.get(container)?.player.dispose();
  players.delete(container);
  container.innerHTML = "";
}

const STATUS_PT = { recording: "em andamento", finished: "concluído", abandoned: "abandonado" } as const;

/** `2026-11-09T10:05:00` -> `09/11 10:05`. */
function shortDate(iso: string): string {
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getDate())}/${p(d.getMonth() + 1)} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

export function sessionRowHtml(r: RehearsalSummary, totalSlides: number | null): string {
  const slides = totalSlides === null ? `${r.slides_recorded}` : `${r.slides_recorded}/${totalSlides}`;
  return `<li><a href="#rehearsal-report=${r.id}">${shortDate(r.started_at)} · ${STATUS_PT[r.status]} · ${slides} slides · ${formatClock(r.total_actual_s)} de ${formatClock(r.total_target_s)}</a></li>`;
}
