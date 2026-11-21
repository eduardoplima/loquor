/** The rehearsal report: cadence against the script's clock, per-slide pacing and timelines,
 * and the discourse feedback. Copy comes from the instance's `RehearsalContext` (Portuguese by
 * default), never from i18n.ts. Rehearsal numbers stand on their own axis: read-aloud-ish
 * delivery of a known script, not formulation. */

import type { RehearsalReport, RehearsalSummary, SlideReport } from "./rehearsalApi";
import { PT_CONTEXT, type RehearsalContext } from "./rehearsalContext";
import type { PlayerHandle } from "./rehearsalPlayer";
import { attachPlayer, buildPlaylist, playerHtml } from "./rehearsalPlayer";
import { timelineHtml } from "./speaking";
import { escapeHtml } from "./ui";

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

const num = (ctx: RehearsalContext, v: number | null, digits = 0): string =>
  v === null ? "—" : v.toFixed(digits).replace(".", ctx.text.decimal);
const pct = (ctx: RehearsalContext, v: number | null): string =>
  v === null ? "—" : ctx.text.percent(Math.round(v * 100));

export function totalsHtml(report: RehearsalReport, ctx: RehearsalContext = PT_CONTEXT): string {
  const s = ctx.text;
  const t = report.totals;
  const crutch = Object.entries(t.crutch_words);
  const crutchHtml = crutch.length
    ? `<p class="muted">${s.crutches}: ${escapeHtml(crutch.map(([w, n]) => `${w} ×${n}`).join(", "))}<br><small>${escapeHtml(t.crutch_caveat)}</small></p>`
    : "";
  return `<div class="summary-strip">
    <div class="metric"><span>${s.timeLabel}</span><strong>${s.timeValue(formatClock(t.actual_s), formatClock(t.target_s), formatDelta(t.delta_s))}</strong></div>
    <div class="metric"><span>${s.paceLabel}</span><strong>${s.paceValue(num(ctx, t.wpm_total), ctx.paceWpm)}</strong></div>
    <div class="metric"><span>${s.phonationLabel}</span><strong>${s.phonationValue(pct(ctx, t.phonation_ratio))}</strong></div>
    <div class="metric"><span>${s.wordsLabel}</span><strong>${t.words_spoken}/${t.words_scripted}</strong> <small>${s.wordsNote}</small></div>
    <div class="metric"><span>${s.pausesLabel}</span><strong>${t.pauses.count}</strong> <small>(${num(ctx, t.pauses.per_minute, 1)}/min)</small></div>
    <div class="metric"><span>${s.nucleiLabel}</span><strong>${num(ctx, t.speech_rate_nuclei_per_s, 1)}</strong></div>
    <div class="metric"><span>${s.runLabel}</span><strong>${s.runValue(num(ctx, t.mean_run_nuclei, 1))}</strong></div>
  </div><p class="rehearsal-edits-summary">${s.slidesEdited(report.slides_edited)} · <a href="${ctx.api.downloadUrl}" download>${s.download}</a></p>${crutchHtml}`;
}

export function checkpointsHtml(report: RehearsalReport, ctx: RehearsalContext = PT_CONTEXT): string {
  const s = ctx.text;
  if (!report.checkpoints.length) return "";
  const rows = report.checkpoints
    .map((c) => {
      const cls = c.delta_s > OFF_PLAN_S ? ' class="late"' : c.delta_s < -OFF_PLAN_S ? ' class="early"' : "";
      return `<tr${cls}><td>S${c.slide_n}</td><td>${formatClock(c.planned_s)}</td><td>${formatClock(c.actual_s)}</td><td>${formatDelta(c.delta_s)}</td></tr>`;
    })
    .join("");
  return `<h3>${s.checkpoints}</h3><table class="checkpoints">
    <thead><tr><th>${s.thSlide}</th><th>${s.thPlanned}</th><th>${s.thActual}</th><th>${s.thDelta}</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

/** One button per failed segment: its analysis can be queued again. */
function reanalyzeButtons(s: SlideReport, ctx: RehearsalContext): string {
  return s.segments
    .filter((seg) => seg.analysis_status === "failed")
    .map((seg) => `<button class="rehearsal-reanalyze" type="button" data-segment="${seg.id}">${ctx.text.reanalyze}</button>`)
    .join(" ");
}

/** The slide's status; the reanalyse buttons only where asked, so each shows once. */
function statusText(s: SlideReport, ctx: RehearsalContext, buttons = true): string {
  const t = ctx.text;
  // No segment at all (never reached, or its upload was lost) is not the same as passing over it.
  if (s.analysis_status === "none") return t.notRecorded;
  if (s.metrics.skipped) return t.skipped;
  if (s.analysis_status === "failed") return buttons ? `${t.noTranscript} ${reanalyzeButtons(s, ctx)}` : t.noTranscript;
  if (s.analysis_status === "pending" || s.analysis_status === "running") return t.analysing;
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

function textsRowHtml(s: SlideReport, ctx: RehearsalContext): string {
  const t = ctx.text;
  const note = s.edited
    ? `<p class="edited-note">${t.editedNote(
        s.edits.length,
        s.edits.map((e) => t.editAt(formatClock(e.elapsed_ms / 1000), e.part)).join("; "),
      )}</p>`
    : "";
  const final = s.edited ? `${note}${paragraphs(s.text_after)}` : `<p class="muted">${t.notEdited}</p>`;
  const spoken = s.transcript
    ? `<p class="spoken">${escapeHtml(s.transcript)}</p>`
    : `<p class="muted">${statusText(s, ctx, false) || "—"}</p>`;
  return `<tr class="texts"><td></td><td colspan="10"><div class="texts-grid"><div><h5>${t.textBefore}</h5>${paragraphs(s.text_before)}</div><div><h5>${t.textFinal}</h5>${final}</div><div><h5>${t.textSpoken}</h5>${spoken}</div></div></td></tr>`;
}

function slideRow(s: SlideReport, thresholdMs: number, ctx: RehearsalContext): string {
  const t = ctx.text;
  const m = s.metrics;
  const duration = s.timeline.reduce((max, iv) => Math.max(max, iv.end_ms), 0);
  const timeline = s.timeline.length
    ? timelineHtml({ duration_ms: duration, threshold_ms: thresholdMs, intervals: s.timeline, pause_locations: [] })
    : "";
  const edges = (m.leading_silence_ms + m.trailing_silence_ms) / 1000; // this slide's own edges
  const longPauses = m.long_pauses.length
    ? `<tr class="long-pauses"><td></td><td colspan="10">${t.longPauses}: ${m.long_pauses
        .map((p) => `${offset(p.start_ms)}–${offset(p.end_ms)}`)
        .join(", ")}</td></tr>`
    : "";
  const play = s.segments.length
    ? ` <button class="rehearsal-play-slide" type="button" data-slide="${m.n}" aria-label="${t.listenSlide(m.n)}">▶</button>`
    : "";
  return `<tr>
    <td>S${m.n}</td><td>${escapeHtml(s.title)}${play}</td>
    <td>${formatClock(m.actual_s)} / ${formatClock(m.target_s)}</td><td>${formatDelta(m.delta_s)}</td>
    <td>${num(ctx, m.wpm_total)}</td>
    <td>${num(ctx, m.speech_rate_nuclei_per_s, 1)}</td><td>${num(ctx, m.mean_run_nuclei, 1)}</td>
    <td>${m.pauses.count}${m.pauses.max_ms === null ? "" : ` (${t.maxPause(num(ctx, m.pauses.max_ms / 1000, 1))})`}</td>
    <td>${num(ctx, edges, 1)} s</td>
    <td class="tl-cell">${timeline}</td>
    <td>${statusText(s, ctx)}</td></tr>${longPauses}${textsRowHtml(s, ctx)}`;
}

export function slidesHtml(report: RehearsalReport, ctx: RehearsalContext = PT_CONTEXT): string {
  if (!report.slides.length) return "";
  const t = ctx.text;
  return `<h3>${t.slides}</h3><table class="slides">
    <thead><tr><th>#</th><th>${t.thTitle}</th><th>${t.thActualPlanned}</th><th>${t.thDelta}</th><th>${t.thWpm}</th><th>${t.thNuclei}</th><th>${t.thRun}</th><th>${t.thPauses}</th><th>${t.thEdges}</th><th>${t.thTimeline}</th><th></th></tr></thead>
    <tbody>${report.slides.map((s) => slideRow(s, report.threshold_ms, ctx)).join("")}</tbody></table>`;
}

const list = (items: string[], cls = ""): string =>
  items.length ? `<ul${cls ? ` class="${cls}"` : ""}>${items.map((i) => `<li>${escapeHtml(i)}</li>`).join("")}</ul>` : "";

/** The coverage codes are the backend's, the same in every language; the label is ours. */
const COVERAGES = ["completa", "parcial", "omitida"] as const;
type Coverage = (typeof COVERAGES)[number];

function coverageBadge(c: string, ctx: RehearsalContext): string {
  return (COVERAGES as readonly string[]).includes(c)
    ? `<span class="coverage coverage-${c}">${ctx.text.coverage[c as Coverage]}</span>`
    : `<span class="coverage">—</span>`;
}

export function feedbackHtml(report: RehearsalReport, ctx: RehearsalContext = PT_CONTEXT): string {
  const t = ctx.text;
  const head = `<h3>${t.feedback}</h3>`;
  switch (report.feedback_status) {
    case "pending":
      return `${head}<p class="muted">${t.feedbackPending}</p>`;
    case "unavailable":
    case "failed":
      return `${head}<p class="caveat">${escapeHtml(report.feedback_error ?? t.feedbackUnavailable)}</p>
        <button id="rehearsal-feedback-retry" type="button">${t.feedbackRetry}</button>`;
    case "none":
      // A single-slide take never asks by itself: the button makes the first request.
      if (report.slide_n != null && report.status === "finished")
        return `${head}<p class="muted">${t.feedbackOnDemand}</p>
        <button id="rehearsal-feedback-retry" type="button">${t.feedbackRequest}</button>`;
      return `${head}<p class="muted">${t.feedbackOff}</p>`;
    case "done": {
      const f = report.feedback;
      if (!f) return `${head}<p class="muted">${t.feedbackOff}</p>`;
      const slides = f.slides
        .map(
          (s) => `<div class="fb-slide"><strong>S${s.n}</strong>
            ${coverageBadge(s.coverage, ctx)}
            ${s.missed_points.length ? `<small>${t.missed}</small>${list(s.missed_points, "small")}` : ""}
            ${s.digressions.length ? `<small>${t.digressions}</small>${list(s.digressions, "small")}` : ""}
            <p>${escapeHtml(s.note)}</p></div>`,
        )
        .join("");
      return `${head}<h4>${t.strengths}</h4>${list(f.overall.strengths)}
        <h4>${t.issues}</h4>${list(f.overall.issues)}
        <h4>${t.suggestions}</h4>${list(f.overall.suggestions)}${slides}`;
    }
  }
}

/** Heads the report of a single-slide take: which slide, and the way straight back into it. */
export function slideTakeHtml(report: RehearsalReport, ctx: RehearsalContext = PT_CONTEXT): string {
  const n = report.slide_n;
  if (n == null) return "";
  const t = ctx.text;
  return `<p class="rehearsal-slide-take"><strong>${t.slideTake(n)}</strong>
    <button class="rehearsal-record-again primary" type="button" data-slide="${n}">${t.recordAgain(n)}</button></p>`;
}

/** The take's player, between the totals and the checkpoints. */
function playerSlot(ctx: RehearsalContext): string {
  return playerHtml(ctx);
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
  ctx: RehearsalContext,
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
  const player = attachPlayer(fresh, buildPlaylist(report, ctx), ctx);
  players.set(container, { sessionId: report.session_id, node: fresh, player });
  return player;
}

export function renderRehearsalReport(
  container: HTMLElement,
  report: RehearsalReport,
  actions: {
    retryFeedback: () => void;
    reanalyze: (segmentId: number) => void;
    /** Starts a new take of the slide of a single-slide report. */
    recordAgain?: (slideN: number) => void;
  },
  ctx: RehearsalContext = PT_CONTEXT,
): void {
  const previous = players.get(container);
  const kept = previous?.sessionId === report.session_id ? previous : undefined;
  if (previous && !kept) previous.player.dispose();
  kept?.node.remove(); // out of the way of innerHTML, put back below as it was
  // A re-render (the report polls) must not take the focus from the record-again button.
  const single = report.slide_n != null;
  const againFocused =
    single && container.querySelector(".rehearsal-record-again") === document.activeElement;
  const firstRender = container.childElementCount === 0;
  container.innerHTML = [
    slideTakeHtml(report, ctx),
    totalsHtml(report, ctx),
    playerSlot(ctx),
    checkpointsHtml(report, ctx),
    slidesHtml(report, ctx),
    feedbackHtml(report, ctx),
  ].join("");
  const player = mountPlayer(container, report, kept, ctx);
  if (player) {
    for (const button of container.querySelectorAll<HTMLButtonElement>(".rehearsal-play-slide"))
      button.addEventListener("click", () => player.playSlide(Number(button.dataset.slide)));
  }
  const again = single ? container.querySelector<HTMLButtonElement>(".rehearsal-record-again") : null;
  if (again) {
    again.addEventListener("click", () => actions.recordAgain?.(Number(again.dataset.slide)));
    // Focused from the start, so Enter or Space goes straight into the next take.
    if (firstRender || againFocused) again.focus();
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

/** One past take, linking to its report. The date is local time: `09/11 10:05` in Portuguese. */
export function sessionRowHtml(
  r: RehearsalSummary,
  totalSlides: number | null,
  ctx: RehearsalContext = PT_CONTEXT,
): string {
  const t = ctx.text;
  const slides = totalSlides === null ? `${r.slides_recorded}` : `${r.slides_recorded}/${totalSlides}`;
  const when = t.shortDate(new Date(r.started_at));
  const actual = formatClock(r.total_actual_s);
  const target = formatClock(r.total_target_s);
  // A single-slide take is not a part of a whole run: it never reads as "1 of N slides".
  const label =
    r.slide_n != null
      ? t.sessionRowSlide(when, t.status[r.status], r.slide_n, actual, target)
      : t.sessionRow(when, t.status[r.status], slides, actual, target);
  return `<li><a href="${ctx.hashes.report(r.id)}">${label}</a></li>`;
}
