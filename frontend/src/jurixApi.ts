/** Fetch helpers and types for the JURIX drills (`/api/jurix`). JURIX scores are their own
 * axis and are never mixed with any other mode's. All copy is English. */

import type { PronunciationResult } from "./api";

const BASE = "/api/jurix";

export type ItemKind = "term" | "number" | "sentence";

export interface JurixItem {
  id: string;
  kind: ItemKind;
  /** For sentences, the script slug (talk, pitch-1, pitch-3, qa). */
  source: string;
  block_n: number | null;
  block_title: string | null;
  category: string | null;
  note: string | null;
  display: string;
  spoken: string;
  attempts: number;
  last_score: number | null;
  best_score: number | null;
  last_attempt_id: number | null;
}

export interface JurixScript {
  slug: string;
  title: string;
  blocks: { n: number; title: string; target_s: number | null }[];
  /** Whether the script has a timed run-through at `/api/jurix/rehearsal/<slug>`. */
  rehearsal?: boolean;
}

export interface LintError {
  kind: string;
  file: string;
  item: string;
  tokens: string[];
  message: string;
}

export interface JurixContent {
  configured: boolean;
  lint_errors: LintError[];
  scripts: JurixScript[];
  items: JurixItem[];
}

export interface AttemptReceipt {
  attempt_id: number;
  item_id: string;
  score: number | null;
  duration_ms: number;
  result: PronunciationResult;
  capture_verification: { ok: boolean; problems: string[] };
}

export interface WeakWord {
  word: string;
  mean_score: number;
  n: number;
  item_ids: string[];
}

export class JurixError extends Error {
  constructor(
    public code: string,
    message: string,
    public status: number,
    public lintErrors: LintError[] = [],
  ) {
    super(message);
  }
}

async function parse<T>(resp: Response): Promise<T> {
  if (resp.ok) return resp.json();
  const body = await resp.json().catch(() => null);
  const detail = body?.detail;
  const code = typeof detail?.code === "string" ? detail.code : "failed";
  const message =
    typeof detail === "string"
      ? detail
      : typeof detail?.message === "string"
        ? detail.message
        : `Request failed (${resp.status})`;
  throw new JurixError(code, message, resp.status, Array.isArray(detail?.lint_errors) ? detail.lint_errors : []);
}

export async function getContent(reload = false): Promise<JurixContent> {
  const data = await parse<Partial<JurixContent>>(
    await fetch(`${BASE}/content${reload ? "?reload=1" : ""}`),
  );
  return {
    configured: data.configured ?? false,
    lint_errors: data.lint_errors ?? [],
    scripts: data.scripts ?? [],
    items: data.items ?? [],
  };
}

export const modelUrl = (itemId: string): string => `${BASE}/items/${encodeURIComponent(itemId)}/model`;

export const attemptClipUrl = (attemptId: number, startMs: number, endMs: number): string =>
  `${BASE}/attempts/${attemptId}/audio/clip?start_ms=${startMs}&end_ms=${endMs}`;

export async function uploadAttempt(
  itemId: string,
  wav: Blob,
  settings: MediaTrackSettings,
): Promise<AttemptReceipt> {
  const form = new FormData();
  form.append("audio", wav, "attempt.wav");
  form.append("capture_meta", JSON.stringify(settings));
  return parse(
    await fetch(`${BASE}/items/${encodeURIComponent(itemId)}/attempts`, { method: "POST", body: form }),
  );
}

export async function getAttempt(attemptId: number): Promise<AttemptReceipt> {
  const body = await parse<Omit<AttemptReceipt, "capture_verification">>(
    await fetch(`${BASE}/attempts/${attemptId}`),
  );
  return { ...body, capture_verification: { ok: true, problems: [] } };
}

export async function getWeakWords(): Promise<WeakWord[]> {
  return (await parse<{ words: WeakWord[] }>(await fetch(`${BASE}/weak-words`))).words;
}

/** Plain-English text for the errors a drill can hit. */
export function attemptErrorMessage(error: unknown): string {
  if (error instanceof JurixError) {
    switch (error.code) {
      case "too_short":
        return "That was too short (under a quarter of a second). Record the whole item.";
      case "too_long":
        return "That recording is longer than 30 seconds. Record one item at a time.";
      case "models_unavailable":
        return "The pronunciation models are not available. Check the local model installation.";
      case "tts_unavailable":
        return "The model voice is not available, so there is nothing to play. Check the local speech engine.";
      case "lint_errors":
        return "The drill content has errors. Fix them and reload the content.";
      case "bad_capture_meta":
      case "processing_failed":
        return "The recording could not be processed. Try again.";
    }
    if (error.status === 404) return "That item no longer exists. Reload the content.";
    return error.message;
  }
  return "Could not reach the server. Check that Loquor is running and try again.";
}
