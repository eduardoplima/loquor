/** The rehearsal script review page: every slide beside an editable text. Pure parts first. */

import type { EditReceipt, Script, ScriptSlide } from "./rehearsalApi";
import { BLOCK_BREAKING_LINE, DOWNLOAD_URL, blockBreakingLine, normalizeScriptText } from "./rehearsalApi";
import { formatClock } from "./rehearsalReport";
import { escapeHtml } from "./ui";

export const EMPTY_TEXT = "O texto não pode ficar vazio.";

export type SaveDecision =
  | { kind: "unchanged" }
  | { kind: "refused"; message: string }
  | { kind: "save"; text: string };

/** What to do with a typed value. Unchanged is checked first so a saved text is never re-refused. */
export function decideSave(value: string, savedText: string): SaveDecision {
  const text = normalizeScriptText(value);
  if (text === savedText) return { kind: "unchanged" };
  if (blockBreakingLine(value)) return { kind: "refused", message: BLOCK_BREAKING_LINE };
  if (text === "") return { kind: "refused", message: EMPTY_TEXT };
  return { kind: "save", text };
}

export function wordCount(text: string): number {
  const body = normalizeScriptText(text);
  return body === "" ? 0 : body.split(/\s+/).length;
}

export function savedAt(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `✓ salvo ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

export function headerHtml(script: Script): string {
  return `<p class="script-review-summary">${escapeHtml(script.title)} · ${script.slides.length} slides · ${formatClock(script.total_target_s)} <a href="${DOWNLOAD_URL}" download>Baixar roteiro atual (.md)</a></p>`;
}

export function scriptRowHtml(slide: ScriptSlide, deck: boolean): string {
  const n = slide.n;
  const thumb = deck
    ? `<iframe tabindex="-1" title="Slide ${n}" data-slide="${n}"></iframe>`
    : `<div class="script-thumb-none">S${n}</div>`;
  const rows = Math.max(4, slide.text.split(/\r\n|\r|\n/).length + 1);
  return `<section class="script-row" data-slide="${n}"><div class="script-thumb">${thumb}</div><div class="script-edit"><h3>S${n} — ${escapeHtml(slide.title)}</h3><small>⏱ ${formatClock(slide.target_s)} · <span class="script-words">${slide.word_count}</span> palavras</small> <span class="script-saved" role="status"></span><textarea class="script-text" data-slide="${n}" rows="${rows}">${escapeHtml(slide.text)}</textarea></div></section>`;
}

export interface ScriptReviewActions {
  save(slideN: number, text: string): Promise<EditReceipt>;
}

/** Task 5 wires the DOM; for now this only assembles the page. */
export function renderScriptReview(
  container: HTMLElement,
  script: Script,
  deck: boolean,
  _actions: ScriptReviewActions,
): { dispose(): void } {
  container.innerHTML = headerHtml(script) + script.slides.map((s) => scriptRowHtml(s, deck)).join("");
  return { dispose() {} };
}
