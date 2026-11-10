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
  pauses: PauseStats;
  long_pauses: ReportInterval[];
  leading_silence_ms: number;
  trailing_silence_ms: number;
  skipped: boolean;
  analysed: boolean;
  speech_ms: number;
  window_ms: number;
}

export interface SlideReport {
  metrics: SlideMetrics;
  title: string;
  transcript: string | null;
  analysis_status: AnalysisStatus;
  timeline: ReportInterval[];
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

export async function finishRehearsal(sessionId: number): Promise<void> {
  await parse(await fetch(`${BASE}/sessions/${sessionId}/finish`, post()));
}

export async function abandonRehearsal(sessionId: number): Promise<void> {
  await parse(await fetch(`${BASE}/sessions/${sessionId}/abandon`, post()));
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
