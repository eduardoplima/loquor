/** The rehearsal routes (`/api/rehearsal`, and each JURIX script's `/api/jurix/rehearsal/<slug>`).
 * Field names mirror the backend JSON exactly. */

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
  /** A single-slide take: slides, totals and feedback cover this slide alone. */
  slide_n?: number | null;
}

export interface RehearsalSummary {
  id: number;
  started_at: string;
  finished_at: string | null;
  status: SessionStatus;
  total_actual_s: number;
  total_target_s: number;
  slides_recorded: number;
  /** A single-slide take; its clocks are that slide's. */
  slide_n?: number | null;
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

/** The texts the server answers with that the client matches by exact value. They are the
 * backend profile's (`loquor/rehearsal/profile.py`), so they differ by language. */
export interface BackendMessages {
  /** `service.DUPLICATE_SEGMENT`: a part it already stored. */
  duplicateSegment: string;
  /** `service.finish`: a finish or abandon of a session that is no longer recording. */
  notRecording: string;
  /** `script.edit_slide`: an edit that changes nothing. */
  sameText: string;
}

export const PT_BACKEND: BackendMessages = {
  duplicateSegment: "segmento já recebido",
  notRecording: "A sessão não está gravando.",
  sameText: "texto igual ao atual",
};

export const EN_BACKEND: BackendMessages = {
  duplicateSegment: "segment already received",
  notRecording: "The session is not recording.",
  sameText: "same as the current text",
};

/** Whether an upload error is worth another attempt. A 4xx (other than a timeout or rate
 * limit) is the server refusing this request, and it will refuse it again. */
export function isRetryableUpload(error: unknown): boolean {
  if (!(error instanceof RehearsalError)) return true;
  return error.status >= 500 || error.status === 408 || error.status === 429 || error.status < 400;
}

/** The server's refusal of a text that would break the script's blocks (`script.normalize_text`);
 * the Portuguese text, kept for the defence rehearsal (`rehearsalStrings` has every language). */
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

export interface SegmentMeta {
  slide_n: number;
  part: number;
  client_started_ms: number | null;
  client_ended_ms: number | null;
}

/** One rehearsal's routes: the defence rehearsal at `/api/rehearsal`, or a JURIX script's at
 * `/api/jurix/rehearsal/<slug>` (same sub-routes and payloads). */
export interface RehearsalApi {
  base: string;
  /** The working script as it stands now, edits applied, as a `.md` file. */
  downloadUrl: string;
  /** A segment's raw recording, as uploaded (WAV). */
  segmentAudioUrl(sessionId: number, segmentId: number): string;
  /** A resend of a part the server already has: the earlier attempt landed but its response
   * was lost. The upload is done, not failed. */
  isDuplicateSegment(status: number, detail: string | undefined): boolean;
  /** A finish whose earlier attempt landed but whose response was lost: already finished. */
  isAlreadyFinished(status: number, detail: string | undefined): boolean;
  isSameText(status: number, detail: string | undefined): boolean;
  getScript(): Promise<Script>;
  /** With `slideN`, a take of that one slide; the script returned is still the whole one. */
  createRehearsal(
    pauseThresholdMs?: number,
    slideN?: number,
  ): Promise<{ id: number; slide_n?: number | null; script: Script }>;
  /** Uploads one part. Parts are numbered by the client, so a retry that arrives after a later
   * part keeps its place. Resolves to null when the server already had this part. */
  uploadSegment(
    sessionId: number,
    wav: Blob,
    settings: MediaTrackSettings,
    meta: SegmentMeta,
  ): Promise<SegmentReceipt | null>;
  /** Saves a typed change to a slide's script, made while paused at this part. A refused text
   * (422) or an unchanged one (409) is a `RehearsalError` that a retry would not fix. */
  saveEdit(
    sessionId: number,
    meta: { slide_n: number; part: number; elapsed_ms: number; text: string },
  ): Promise<EditReceipt>;
  /** Saves a slide's script text outside a take. A refused text (422) or an unchanged one (409)
   * is a `RehearsalError` that a retry would not fix. */
  saveScriptSlide(slide_n: number, text: string): Promise<EditReceipt>;
  /** Closes the session. A resend after a lost response finds it finished: that is success. */
  finishRehearsal(sessionId: number): Promise<void>;
  /** `keepalive` lets the request outlive a page that is being closed. */
  abandonRehearsal(sessionId: number, opts?: { keepalive?: boolean }): Promise<void>;
  /** Queues a failed segment's analysis again. */
  reanalyzeSegment(sessionId: number, segmentId: number): Promise<void>;
  retryFeedback(sessionId: number): Promise<void>;
  listRehearsals(): Promise<RehearsalSummary[]>;
  getRehearsalReport(sessionId: number, thresholdMs?: number): Promise<RehearsalReport>;
}

export function createRehearsalApi(base: string, messages: BackendMessages): RehearsalApi {
  const conflict = (text: string) => (status: number, detail: string | undefined) =>
    status === 409 && detail === text;
  const isDuplicateSegment = conflict(messages.duplicateSegment);
  const isAlreadyFinished = conflict(messages.notRecording);
  return {
    base,
    downloadUrl: `${base}/script/download`,
    segmentAudioUrl: (sessionId, segmentId) =>
      `${base}/sessions/${sessionId}/segments/${segmentId}/audio`,
    isDuplicateSegment,
    isAlreadyFinished,
    isSameText: conflict(messages.sameText),

    async getScript() {
      return parse(await fetch(`${base}/script`));
    },

    async createRehearsal(pauseThresholdMs, slideN) {
      const body = {
        ...(pauseThresholdMs === undefined ? {} : { pause_threshold_ms: pauseThresholdMs }),
        ...(slideN === undefined ? {} : { slide_n: slideN }),
      };
      return parse(await fetch(`${base}/sessions`, post(body)));
    },

    async uploadSegment(sessionId, wav, settings, meta) {
      const form = new FormData();
      form.append("audio", wav, `slide-${meta.slide_n}-${meta.part}.wav`);
      form.append("capture_meta", JSON.stringify(settings));
      form.append("segment_meta", JSON.stringify(meta));
      try {
        return await parse<SegmentReceipt>(
          await fetch(`${base}/sessions/${sessionId}/segments`, { method: "POST", body: form }),
        );
      } catch (error) {
        if (error instanceof RehearsalError && isDuplicateSegment(error.status, error.message))
          return null;
        throw error;
      }
    },

    async saveEdit(sessionId, meta) {
      return parse(await fetch(`${base}/sessions/${sessionId}/edits`, post(meta)));
    },

    async saveScriptSlide(slide_n, text) {
      return parse(
        await fetch(`${base}/script/slides/${slide_n}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text }),
        }),
      );
    },

    async finishRehearsal(sessionId) {
      try {
        await parse(await fetch(`${base}/sessions/${sessionId}/finish`, post()));
      } catch (error) {
        if (error instanceof RehearsalError && isAlreadyFinished(error.status, error.message)) return;
        throw error;
      }
    },

    async abandonRehearsal(sessionId, opts = {}) {
      const init = opts.keepalive ? { ...post(), keepalive: true } : post();
      await parse(await fetch(`${base}/sessions/${sessionId}/abandon`, init));
    },

    async reanalyzeSegment(sessionId, segmentId) {
      await parse(await fetch(`${base}/sessions/${sessionId}/segments/${segmentId}/reanalyze`, post()));
    },

    async retryFeedback(sessionId) {
      await parse(await fetch(`${base}/sessions/${sessionId}/feedback/retry`, post()));
    },

    async listRehearsals() {
      return parse(await fetch(`${base}/sessions`));
    },

    async getRehearsalReport(sessionId, thresholdMs) {
      const q = thresholdMs !== undefined ? `?threshold_ms=${thresholdMs}` : "";
      return parse(await fetch(`${base}/sessions/${sessionId}/report${q}`));
    },
  };
}

/** The defence rehearsal's routes, and its functions as plain exports. */
export const PT_API = createRehearsalApi("/api/rehearsal", PT_BACKEND);

export const DOWNLOAD_URL = PT_API.downloadUrl;
export const SAME_TEXT = PT_BACKEND.sameText;
export const {
  segmentAudioUrl,
  isDuplicateSegment,
  isAlreadyFinished,
  isSameText,
  getScript,
  createRehearsal,
  uploadSegment,
  saveEdit,
  saveScriptSlide,
  finishRehearsal,
  abandonRehearsal,
  reanalyzeSegment,
  retryFeedback,
  listRehearsals,
  getRehearsalReport,
} = PT_API;
