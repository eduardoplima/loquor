/** The rehearsal script review page: every slide beside an editable text. Pure parts first. */

import type { EditReceipt, Script, ScriptSlide } from "./rehearsalApi";
import {
  BLOCK_BREAKING_LINE,
  DOWNLOAD_URL,
  RehearsalError,
  blockBreakingLine,
  isSameText,
  normalizeScriptText,
} from "./rehearsalApi";
import { DECK_URL, showDeckSlide } from "./rehearsalDeck";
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
  return `<p class="script-review-summary"><a href="#rehearsal">← Ensaio</a> ${escapeHtml(script.title)} · ${script.slides.length} slides · ${formatClock(script.total_target_s)} <a href="${DOWNLOAD_URL}" download>Baixar roteiro atual (.md)</a></p>`;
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

/** Renders the page into `container` and wires each slide's textarea: a save on blur or
 * Ctrl/Cmd+Enter, Esc back to the saved text. The deck thumbnails load as they near the
 * viewport. `dispose()` stops the thumbnail observer. */
export function renderScriptReview(
  container: HTMLElement,
  script: Script,
  deck: boolean,
  actions: ScriptReviewActions,
): { dispose(): void } {
  container.innerHTML = headerHtml(script) + script.slides.map((s) => scriptRowHtml(s, deck)).join("");
  for (const slide of script.slides) {
    const row = container.querySelector<HTMLElement>(`.script-row[data-slide="${slide.n}"]`);
    if (row) wireRow(row, slide.n, slide.text, actions);
  }
  const frames = [...container.querySelectorAll<HTMLIFrameElement>(".script-thumb iframe")];
  const loadFrame = (iframe: HTMLIFrameElement) => {
    if (iframe.src) return;
    const n = Number(iframe.dataset.slide);
    iframe.addEventListener("load", () => showDeckSlide(iframe, n));
    iframe.src = DECK_URL;
  };
  if (typeof IntersectionObserver === "undefined") {
    frames.forEach(loadFrame);
    return { dispose() {} };
  }
  const observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        loadFrame(entry.target as HTMLIFrameElement);
        observer.unobserve(entry.target);
      }
    },
    { rootMargin: "400px" },
  );
  frames.forEach((frame) => observer.observe(frame));
  return { dispose: () => observer.disconnect() };
}

function wireRow(row: HTMLElement, n: number, initialText: string, actions: ScriptReviewActions): void {
  const field = row.querySelector<HTMLTextAreaElement>("textarea.script-text");
  const words = row.querySelector<HTMLElement>(".script-words");
  const status = row.querySelector<HTMLElement>(".script-saved");
  if (!field || !words || !status) return;
  let savedText = initialText;
  let saving = false; // a blur fired by disabling the field must not send twice

  const setStatus = (text: string, kind?: "ok" | "error") => {
    status.textContent = text;
    status.className = kind ? `script-saved ${kind}` : "script-saved";
  };
  const saved = (text: string, wordTotal: number) => {
    savedText = text;
    field.value = text;
    words.textContent = String(wordTotal);
    setStatus(savedAt(new Date()), "ok");
  };

  const commit = async (): Promise<void> => {
    if (saving) return;
    const decision = decideSave(field.value, savedText);
    if (decision.kind === "unchanged") return;
    if (decision.kind === "refused") {
      setStatus(decision.message, "error");
      return;
    }
    saving = true;
    const hadFocus = document.activeElement === field;
    field.disabled = true;
    try {
      const receipt = await actions.save(n, decision.text);
      saved(receipt.text, receipt.word_count);
    } catch (error) {
      if (error instanceof RehearsalError && isSameText(error.status, error.message))
        saved(decision.text, wordCount(decision.text));
      else setStatus(error instanceof Error && error.message ? error.message : String(error), "error");
    } finally {
      field.disabled = false;
      saving = false;
      // Ctrl+Enter keeps the caret in the field, unless the focus moved on meanwhile.
      if (hadFocus && (document.activeElement === null || document.activeElement === document.body))
        field.focus();
    }
  };

  field.addEventListener("input", () => {
    words.textContent = String(wordCount(field.value));
    setStatus("");
  });
  field.addEventListener("blur", () => void commit());
  field.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      void commit();
    } else if (event.key === "Escape") {
      event.stopPropagation(); // the take's Esc handler must never see it
      field.value = savedText;
      words.textContent = String(wordCount(savedText));
      setStatus("");
    }
  });
}
