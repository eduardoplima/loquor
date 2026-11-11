/** The rehearsal routes (`/api/rehearsal`). Field names mirror the backend JSON exactly. */

import type { PauseStats } from "./api";

export type { PauseStats };

export interface ScriptSlide {
  n: number;
  title: string;
  target_s: number;
  text: string;
  word_count: number;
}

export interface Script {
  title: string;
  slides: ScriptSlide[];
  checkpoints: { slide_n: number; at_s: number }[];
  total_target_s: number;
}

export type SessionStatus = "recording" | "finished" | "abandoned";
export type FeedbackStatus = "none" | "pending" | "done" | "failed" | "unavailable";
export type AnalysisStatus = "pending" | "running" | "done" | "failed";
/** A slide's status in the report: "none" when it has no segment at all. */
export type SlideStatus = AnalysisStatus | "none";

export interface ReportInterval {
  kind: "speech" | "silence";
  start_ms: number;
  end_ms: number;
}

export interface SlideMetrics {
  n: number;
  target_s: number;
  actual_s: number;
  delta_s: number;
  words_scripted: number;
  words_spoken: number;
  wpm_total: number | null;
  wpm_speaking: number | null;
  spoken_ratio: number | null;
  phonation_ratio: number | null;
  articulation_nuclei_per_s: number | null;
  speech_rate_nuclei_per_s: number | null;
  mean_run_nuclei: number | null;
  runs: number;
  nuclei: number;
  pauses: PauseStats;
  long_pauses: ReportInterval[];
  leading_silence_ms: number;
  trailing_silence_ms: number;
  skipped: boolean;
  analysed: boolean;
  recorded: boolean;
  speech_ms: number;
  window_ms: number;
}

export interface SlideReport {
  metrics: SlideMetrics;
  title: string;
  transcript: string | null;
  text_before: string;
  text_after: string;
  edited: boolean;
  edits: { id: number; part: number; elapsed_ms: number; created_at: string }[];
  analysis_status: SlideStatus;
  timeline: ReportInterval[];
  segments: SegmentRef[];
}

/** One recorded part of a slide; its raw audio is at `segmentAudioUrl`. */
export interface SegmentRef {
  id: number;
  part: number;
  analysis_status: AnalysisStatus;
  duration_ms: number;
}

export interface CheckpointRow {
  slide_n: number;
  planned_s: number;
  actual_s: number;
  delta_s: number;
}

export interface Totals {
  target_s: number;
  actual_s: number;
  delta_s: number;
  words_scripted: number;
  words_spoken: number;
  wpm_total: number | null;
  phonation_ratio: number | null;
  speech_rate_nuclei_per_s: number | null;
  mean_run_nuclei: number | null;
  runs: number;
  pauses: PauseStats;
  crutch_words: Record<string, number>;
  crutch_caveat: string;
}

export interface RehearsalFeedback {
  overall: { strengths: string[]; issues: string[]; suggestions: string[] };
  slides: {
    n: number;
    coverage: "completa" | "parcial" | "omitida";
    missed_points: string[];
    digressions: string[];
    note: string;
  }[];
}

export interface RehearsalReport {
  session_id: number;
  started_at: string;
  finished_at: string | null;
  status: SessionStatus;
  threshold_ms: number;
  analysis_pending: number;
  slides_edited: number;
  slides: SlideReport[];
  checkpoints: CheckpointRow[];
  totals: Totals;
  feedback_status: FeedbackStatus;
  feedback: RehearsalFeedback | null;
  feedback_error: string | null;
  feedback_model: string | null;
}

export interface RehearsalSummary {
  id: number;
  started_at: string;
  finished_at: string | null;
  status: SessionStatus;
  total_actual_s: number;
  total_target_s: number;
  slides_recorded: number;
}

export interface SegmentReceipt {
  segment_id: number;
  slide_n: number;
  part: number;
  duration_ms: number;
  capture_verification: { ok: boolean; problems: string[] };
}

export interface EditReceipt {
  edit_id: number;
  slide_n: number;
  text: string;
  word_count: number;
}

/** An HTTP error from the rehearsal routes, carrying the server's `detail` text. */
export class RehearsalError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function parse<T>(resp: Response): Promise<T> {
  if (resp.ok) return resp.json();
  const body = await resp.json().catch(() => null);
  const detail = body?.detail;
  throw new RehearsalError(
    resp.status,
    typeof detail === "string" ? detail : `${resp.status} ${resp.statusText}`,
  );
}

const post = (body?: unknown): RequestInit =>
  body === undefined
    ? { method: "POST" }
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };

const BASE = "/api/rehearsal";

/** A segment's raw recording, as uploaded (WAV). */
export const segmentAudioUrl = (sessionId: number, segmentId: number) =>
  `${BASE}/sessions/${sessionId}/segments/${segmentId}/audio`;

/** The working script as it stands now, edits applied, as a `.md` file. */
export const DOWNLOAD_URL = "/api/rehearsal/script/download";

export async function getScript(): Promise<Script> {
  return parse(await fetch(`${BASE}/script`));
}

export async function createRehearsal(
  pauseThresholdMs?: number,
): Promise<{ id: number; script: Script }> {
  const body = pauseThresholdMs === undefined ? {} : { pause_threshold_ms: pauseThresholdMs };
  return parse(await fetch(`${BASE}/sessions`, post(body)));
}

/** The server's answer to a part it already stored (`service.DUPLICATE_SEGMENT`). */
const DUPLICATE_SEGMENT = "segmento já recebido";

/** A resend of a part the server already has: the earlier attempt landed but its response
 * was lost. The upload is done, not failed. */
export function isDuplicateSegment(status: number, detail: string | undefined): boolean {
  return status === 409 && detail === DUPLICATE_SEGMENT;
}

/** The server's answer to a finish or abandon of a session that is no longer recording
 * (`service.finish`). */
const NOT_RECORDING = "A sessão não está gravando.";

/** A finish whose earlier attempt landed but whose response was lost: already finished. */
export function isAlreadyFinished(status: number, detail: string | undefined): boolean {
  return status === 409 && detail === NOT_RECORDING;
}

/** Whether an upload error is worth another attempt. A 4xx (other than a timeout or rate
 * limit) is the server refusing this request, and it will refuse it again. */
export function isRetryableUpload(error: unknown): boolean {
  if (!(error instanceof RehearsalError)) return true;
  return error.status >= 500 || error.status === 408 || error.status === 429 || error.status < 400;
}

/** Uploads one part. Parts are numbered by the client, so a retry that arrives after a later
 * part keeps its place. Resolves to null when the server already had this part. */
export async function uploadSegment(
  sessionId: number,
  wav: Blob,
  settings: MediaTrackSettings,
  meta: {
    slide_n: number;
    part: number;
    client_started_ms: number | null;
    client_ended_ms: number | null;
  },
): Promise<SegmentReceipt | null> {
  const form = new FormData();
  form.append("audio", wav, `slide-${meta.slide_n}-${meta.part}.wav`);
  form.append("capture_meta", JSON.stringify(settings));
  form.append("segment_meta", JSON.stringify(meta));
  try {
    return await parse<SegmentReceipt>(
      await fetch(`${BASE}/sessions/${sessionId}/segments`, { method: "POST", body: form }),
    );
  } catch (error) {
    if (error instanceof RehearsalError && isDuplicateSegment(error.status, error.message))
      return null;
    throw error;
  }
}

/** The server's refusal of a text that would break the script's blocks (`script.normalize_text`). */
export const BLOCK_BREAKING_LINE =
  "o texto não pode ter linha começando com '## ' nem uma linha '---'";

/** Whether a typed text has a line that would start a new block when the script is rendered
 * back to `.md`: the server refuses it with 422 (`script.normalize_text`). */
export function blockBreakingLine(text: string): boolean {
  return text.split(/\r\n|\r|\n/).some((line) => line.startsWith("## ") || line.trim() === "---");
}

/** The server's body rules (`script.normalize_text`), so an edit is compared and queued as the
 * server will store it: trim, drop one edge `"` on each side, collapse 3+ newlines to 2, trim. */
export function normalizeScriptText(text: string): string {
  let body = text.trim();
  if (body.startsWith('"')) body = body.slice(1);
  if (body.endsWith('"')) body = body.slice(0, -1);
  return body.trim().replace(/\n{3,}/g, "\n\n");
}

/** Saves a typed change to a slide's script, made while paused at this part. A refused text
 * (422) or an unchanged one (409) is a `RehearsalError` that a retry would not fix. */
export async function saveEdit(
  sessionId: number,
  meta: { slide_n: number; part: number; elapsed_ms: number; text: string },
): Promise<EditReceipt> {
  return parse(await fetch(`${BASE}/sessions/${sessionId}/edits`, post(meta)));
}

/** The server's refusal of a script edit that changes nothing (`script.edit_slide`). */
export const SAME_TEXT = "texto igual ao atual";

export function isSameText(status: number, detail: string | undefined): boolean {
  return status === 409 && detail === SAME_TEXT;
}

/** Saves a slide's script text outside a take. A refused text (422) or an unchanged one (409)
 * is a `RehearsalError` that a retry would not fix. */
export async function saveScriptSlide(slide_n: number, text: string): Promise<EditReceipt> {
  return parse(
    await fetch(`${BASE}/script/slides/${slide_n}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    }),
  );
}

/** Closes the session. A resend after a lost response finds it finished: that is success. */
export async function finishRehearsal(sessionId: number): Promise<void> {
  try {
    await parse(await fetch(`${BASE}/sessions/${sessionId}/finish`, post()));
  } catch (error) {
    if (error instanceof RehearsalError && isAlreadyFinished(error.status, error.message)) return;
    throw error;
  }
}

/** `keepalive` lets the request outlive a page that is being closed. */
export async function abandonRehearsal(
  sessionId: number,
  opts: { keepalive?: boolean } = {},
): Promise<void> {
  const init = opts.keepalive ? { ...post(), keepalive: true } : post();
  await parse(await fetch(`${BASE}/sessions/${sessionId}/abandon`, init));
}

/** Queues a failed segment's analysis again. */
export async function reanalyzeSegment(sessionId: number, segmentId: number): Promise<void> {
  await parse(await fetch(`${BASE}/sessions/${sessionId}/segments/${segmentId}/reanalyze`, post()));
}

export async function retryFeedback(sessionId: number): Promise<void> {
  await parse(await fetch(`${BASE}/sessions/${sessionId}/feedback/retry`, post()));
}

export async function listRehearsals(): Promise<RehearsalSummary[]> {
  return parse(await fetch(`${BASE}/sessions`));
}

export async function getRehearsalReport(
  sessionId: number,
  thresholdMs?: number,
): Promise<RehearsalReport> {
  const q = thresholdMs !== undefined ? `?threshold_ms=${thresholdMs}` : "";
  return parse(await fetch(`${BASE}/sessions/${sessionId}/report${q}`));
}
