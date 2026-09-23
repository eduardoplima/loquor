/** The drills. Dialogue (the game) is a third mode whose metrics are pooled per scene and
 * never share an axis with these; the drill endpoints refuse it. */
export type DrillMode = "read_aloud" | "spontaneous";
export type Mode = DrillMode | "dialogue";
export type Language = "en" | "fr";

export interface SessionInfo {
  id: number;
  mode: Mode;
  language: Language;
  pause_threshold_ms: number;
  created_at: string;
  recording_id: number | null;
}

export interface SessionDetail extends SessionInfo {
  duration_ms: number | null;
}

export interface UploadResult {
  id: number;
  wav_path: string;
  duration_ms: number;
  capture_verification: { ok: boolean; problems: string[] };
}

async function checkOk(resp: Response): Promise<Response> {
  if (!resp.ok) throw new Error(`${resp.status} ${await resp.text()}`);
  return resp;
}

export async function createSession(mode: DrillMode, language: Language = "en"): Promise<{ id: number }> {
  const resp = await fetch("/api/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode, language }),
  });
  return (await checkOk(resp)).json();
}

export async function listSessions(): Promise<SessionInfo[]> {
  return (await checkOk(await fetch("/api/sessions"))).json();
}

export async function getSession(sessionId: number): Promise<SessionDetail> {
  return (await checkOk(await fetch(`/api/sessions/${sessionId}`))).json();
}

export async function uploadRecording(
  sessionId: number,
  wav: Blob,
  captureSettings: MediaTrackSettings,
): Promise<UploadResult> {
  const form = new FormData();
  form.append("audio", wav, "recording.wav");
  form.append("capture_meta", JSON.stringify(captureSettings));
  const resp = await fetch(`/api/sessions/${sessionId}/recordings`, {
    method: "POST",
    body: form,
  });
  return (await checkOk(resp)).json();
}

export interface HistogramBin {
  lo_ms: number;
  hi_ms: number | null;
  count: number;
}

export interface PauseStats {
  count: number;
  total_ms: number;
  mean_ms: number | null;
  max_ms: number | null;
  per_minute: number;
  histogram: HistogramBin[];
}

export interface AnalysisResult {
  recording_id: number;
  mode: Mode;
  threshold_ms: number;
  duration_ms: number;
  phonation_time_ratio: number;
  syllable_nuclei_count: number;
  articulation_rate_acoustic: number | null;
  pause_stats: PauseStats;
  intervals: { kind: "speech" | "silence"; start_ms: number; end_ms: number }[];
}

export async function getAnalysis(
  recordingId: number,
  thresholdMs?: number,
): Promise<AnalysisResult> {
  const q = thresholdMs !== undefined ? `?threshold_ms=${thresholdMs}` : "";
  return (
    await checkOk(await fetch(`/api/recordings/${recordingId}/analysis${q}`))
  ).json();
}

export interface TextItem {
  id: number;
  title: string;
  body: string;
  difficulty: string | null;
  language: Language;
}

export interface ReadingWord {
  position: number;
  op: "match" | "substitute" | "skip" | "insert";
  ref_index: number | null;
  ref_word: string | null;
  spoken_word: string | null;
  start_ms: number | null;
  end_ms: number | null;
  confidence: number | null;
}

export interface ReadingResult {
  recording_id: number;
  reference: { title: string; body: string } | null;
  words: ReadingWord[];
  summary: {
    accuracy: number;
    hesitation_ms: number;
    articulation_rate_acoustic: number | null;
  };
}

export async function listTexts(language: Language = "en"): Promise<TextItem[]> {
  return (await checkOk(await fetch(`/api/texts?language=${language}`))).json();
}

export async function createText(
  title: string,
  body: string,
  difficulty: string | null,
  language: Language = "en",
): Promise<{ id: number }> {
  const resp = await fetch("/api/texts", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title, body, difficulty, language }),
  });
  return (await checkOk(resp)).json();
}

export async function createSessionWithText(
  mode: DrillMode,
  textId: number | null,
  language: Language = "en",
): Promise<{ id: number }> {
  const resp = await fetch("/api/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(
      textId === null ? { mode, language } : { mode, text_id: textId, language },
    ),
  });
  return (await checkOk(resp)).json();
}

export async function getReading(recordingId: number): Promise<ReadingResult> {
  return (
    await checkOk(await fetch(`/api/recordings/${recordingId}/reading`))
  ).json();
}

export function audioUrl(recordingId: number): string {
  return `/api/recordings/${recordingId}/audio`;
}

export interface SpokenWord {
  position: number;
  text: string;
  start_ms: number | null;
  end_ms: number | null;
  syllables: number;
  syllable_method: "cmudict" | "rule" | "none";
}

export interface SpeakingResult {
  recording_id: number;
  prompt: { title: string; body: string } | null;
  transcript: string;
  words: SpokenWord[];
  metrics: {
    speech_rate: number;
    articulation_rate_text: number | null;
    articulation_rate_acoustic: number | null;
    phonation_time_ratio: number;
    mean_length_of_run: number | null;
  };
  repair: RepairSection;
  pause_locations: PauseLocationInfo[];
  breakdown: BreakdownSection;
  syllable_fallback_rate: number;
  pause_stats: PauseStats;
  intervals: { kind: "speech" | "silence"; start_ms: number; end_ms: number }[];
  threshold_ms: number;
  duration_ms: number;
}

export async function listPrompts(language: Language = "en"): Promise<TextItem[]> {
  return (await checkOk(await fetch(`/api/prompts?language=${language}`))).json();
}

export async function createPrompt(
  title: string,
  body: string,
  difficulty: string | null,
  language: Language = "en",
): Promise<{ id: number }> {
  const resp = await fetch("/api/prompts", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title, body, difficulty, language }),
  });
  return (await checkOk(resp)).json();
}

export async function createSpontaneousSession(
  promptId: number | null,
  language: Language = "en",
): Promise<{ id: number }> {
  const resp = await fetch("/api/sessions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(
      promptId === null
        ? { mode: "spontaneous", language }
        : { mode: "spontaneous", prompt_id: promptId, language },
    ),
  });
  return (await checkOk(resp)).json();
}

export async function getSpeaking(
  recordingId: number,
): Promise<SpeakingResult> {
  return (
    await checkOk(await fetch(`/api/recordings/${recordingId}/speaking`))
  ).json();
}

export interface PronunciationPhone {
  phone: string;
  ipa: string;
  start_ms: number;
  end_ms: number;
  score: number;
  error_probability: number;
  gop: number;
}

export interface PronunciationWord {
  playback_start_ms?: number | null;
  playback_end_ms?: number | null;
  position: number;
  word: string;
  status: "experimental" | "not_assessed";
  reason: string | null;
  score: number | null;
  start_ms: number | null;
  end_ms: number | null;
  phones: PronunciationPhone[];
  expected_phones?: string[];
  heard_phones?: string[];
}

export interface PronunciationResult {
  score_kind?: "model_prediction" | "phoneme_similarity";
  recognized_ipa?: string | null;
  model_version: string;
  target_accent: string;
  calibration: string;
  transcript: string;
  words: PronunciationWord[];
  caveat: string;
}

export class PronunciationError extends Error {
  constructor(public code: string, message: string) { super(message); }
}

export async function assessPronunciation(
  recordingId: number,
  transcript?: string,
): Promise<PronunciationResult> {
  const resp = await fetch(`/api/recordings/${recordingId}/pronunciation`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(transcript ? { transcript } : {}),
  });
  if (!resp.ok) {
    const body = await resp.json().catch(() => null);
    const detail = body?.detail;
    throw new PronunciationError(
      typeof detail?.code === "string" ? detail.code : "processing_failed",
      typeof detail === "string" ? detail : typeof detail?.message === "string" ? detail.message : `Assessment failed (${resp.status})`,
    );
  }
  return resp.json();
}

export async function getSavedPronunciation(
  recordingId: number,
): Promise<PronunciationResult | null> {
  const resp = await fetch(`/api/recordings/${recordingId}/pronunciation`);
  if (resp.status === 404) return null;
  return (await checkOk(resp)).json();
}

export interface RepairMetric {
  count: number;
  per_minute: number;
  confidence: "low" | "medium";
  caveat: string;
  acoustic_candidates?: { count: number; total_ms: number };
}

export interface RepairSection {
  filled_pauses: RepairMetric;
  repetitions: RepairMetric;
  false_starts: RepairMetric;
}

export interface PauseLocationInfo {
  start_ms: number;
  end_ms: number;
  location: "mid_clause" | "end_clause" | "edge";
  gap: number | null;
}

export interface BreakdownSection {
  mid_clause_pause_count: number;
  end_clause_pause_count: number;
  mid_clause_pause_rate_per_min: number;
  end_clause_pause_rate_per_min: number;
  caveat: string;
}
