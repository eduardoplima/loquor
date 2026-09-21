import { t } from "./i18n";
import { escapeHtml } from "./ui";
import type { Mode } from "./api";

export interface TrendPoint {
  recording_id: number;
  created_at: string;
  value: number;
}

export interface TrendsResult {
  mode: Mode;
  threshold_ms: number | null;
  series: Record<string, TrendPoint[]>;
}

export async function getTrends(
  mode: Mode,
  thresholdMs?: number,
): Promise<TrendsResult> {
  const q = thresholdMs !== undefined ? `?threshold_ms=${thresholdMs}` : "";
  const resp = await fetch(`/api/trends/${mode}${q}`);
  if (!resp.ok) throw new Error(`${resp.status} ${await resp.text()}`);
  return resp.json();
}

// Display order and labels per mode; a metric of one mode NEVER renders in the other.
const LABELS: Record<Mode, [string, string][]> = {
  read_aloud: [
    ["accuracy", "Accuracy"],
    ["articulation_rate_acoustic", "Articulation rate (acoustic, syll/s)"],
    ["hesitation_ms", "Hesitation time (ms)"],
    ["phonation_time_ratio", "Phonation time ratio"],
    ["pause_count", "Pause count"],
    ["mean_pause_ms", "Mean pause (ms)"],
  ],
  spontaneous: [
    ["speech_rate", "Speech rate (syll/s)"],
    ["articulation_rate_text", "Articulation rate (text, syll/s)"],
    ["articulation_rate_acoustic", "Articulation rate (acoustic, syll/s)"],
    ["phonation_time_ratio", "Phonation time ratio"],
    ["mean_length_of_run", "Mean length of run (syll)"],
    ["mid_clause_pause_rate_per_min", "Mid-clause pauses /min"],
    ["end_clause_pause_rate_per_min", "Clause-boundary pauses /min"],
    ["filled_pauses_per_min", "Filled pauses /min"],
    ["repetitions_per_min", "Repetitions /min"],
    ["false_starts_per_min", "False starts /min"],
    ["pause_count", "Pause count"],
    ["mean_pause_ms", "Mean pause (ms)"],
  ],
};

const W = 220;
const H = 56;
const PAD = 6;

/** Single-series line: 2px stroke, 8px hover targets with native tooltips,
 *  last value direct-labeled. One metric per chart — modes never share an axis. */
function sparkline(points: TrendPoint[]): string {
  if (points.length === 0) return "";
  const values = points.map((p) => p.value);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const x = (i: number) =>
    points.length === 1
      ? W / 2
      : PAD + (i * (W - 2 * PAD)) / (points.length - 1);
  const y = (v: number) => H - PAD - ((v - min) / span) * (H - 2 * PAD);
  const path = points
    .map((p, i) => `${x(i).toFixed(1)},${y(p.value).toFixed(1)}`)
    .join(" ");
  const dots = points
    .map(
      (p, i) =>
        `<circle cx="${x(i).toFixed(1)}" cy="${y(p.value).toFixed(1)}" r="4"
           fill="var(--trend-line)"><title>${escapeHtml(p.created_at.slice(0, 16))}
${p.value.toFixed(3)}</title></circle>`,
    )
    .join("");
  return `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${t("Metric values over successive practice sessions")}">
    <line x1="${PAD}" y1="${H - PAD}" x2="${W - PAD}" y2="${H - PAD}"
          stroke="#e5e2da" stroke-width="1"/>
    <polyline points="${path}" fill="none" stroke="var(--trend-line)" stroke-width="2"
              stroke-linejoin="round" stroke-linecap="round"/>
    ${dots}
  </svg>`;
}

export function renderTrends(
  container: HTMLElement,
  result: TrendsResult,
): void {
  const cards = LABELS[result.mode]
    .filter(([key]) => (result.series[key] ?? []).length > 0)
    .map(([key, label]) => {
      const points = result.series[key];
      const last = points[points.length - 1].value;
      return `<div class="trend-card">
        <div class="trend-label">${t(label)}</div>
        <div class="trend-last">${last.toFixed(2)}</div>
        ${sparkline(points)}
      </div>`;
    })
    .join("");
  const title =
    result.mode === "read_aloud"
      ? "Mode A — read-aloud"
      : "Mode B — spontaneous";
  container.innerHTML = cards
    ? `<h3>${t(title)}</h3><div class="trend-grid">${cards}</div>`
    : `<h3>${t(title)}</h3><p class="empty-progress">${t("Your progress starts with one recording.")}<br />${t("No recordings yet in this mode. Practise a little, then come back to see your rhythm take shape.")}</p>`;
}
