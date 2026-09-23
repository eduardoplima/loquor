import type { Language } from "./api";

export interface ScenarioCharacter {
  id: string;
  name: string;
  description: string;
  voice_slot: string;
}

export interface Scenario {
  id: number;
  title: string;
  language: Language;
  setting: string;
  player_role: string;
  goal: string;
  characters: ScenarioCharacter[];
  max_player_turns: number;
  is_seed: boolean;
}

export interface GameStatus {
  gm: { available: boolean; reason: string | null; name: string };
  tts: { available: boolean; reason: string | null; engine: string };
}

export interface GameSegment {
  id: number;
  speaker: string;
  /** The character's name; null for the narrator. */
  name: string | null;
  audio_url: string;
}

/** What play is allowed to know: audio and state, never the lines or the transcript. */
export interface GameView {
  session_id: number;
  result: "reply" | "no_speech";
  game_status: "ongoing" | "resolved" | "failed" | "turn_cap" | "abandoned";
  player_turns_used: number;
  max_player_turns: number;
  turn?: { turn_index: number; scene_status: string; segments: GameSegment[] };
  capture_verification?: { ok: boolean; problems: string[] };
}

export interface ReportGmLine {
  kind: "gm";
  turn_index: number;
  scene_status: string;
  segments: (GameSegment & { text: string })[];
}

export interface ReportPlayerLine {
  kind: "player";
  turn_index: number;
  outcome: "spoken" | "no_speech";
  text: string | null;
  recording_id: number;
  audio_url: string;
  analysis_status: "pending" | "running" | "done" | "failed" | "skipped";
  analysis_error: string | null;
  pre_record_gap_ms: number | null;
  replay_count: number;
  /** Present once the turn's analysis is done. */
  duration_ms?: number;
  intervals?: { kind: "speech" | "silence"; start_ms: number; end_ms: number }[];
  pause_locations?: { start_ms: number; end_ms: number; location: string }[];
  latency?: { latency_ms: number | null; flags: string[] };
}

export interface DialogueMetrics {
  turn_count: number;
  total_window_ms: number;
  total_phonation_ms: number;
  total_syllables: number;
  speech_rate: number | null;
  articulation_rate_text: number | null;
  articulation_rate_acoustic: number | null;
  phonation_time_ratio: number | null;
  mean_length_of_run: number | null;
  short_turn_count: number;
  pause_count: number;
  mean_pause_ms: number | null;
  pauses_per_minute: number | null;
  mid_clause_pauses: number;
  end_clause_pauses: number;
  mid_clause_pauses_per_minute: number | null;
  end_clause_pauses_per_minute: number | null;
  filled_pauses: number;
  repetitions: number;
  false_starts: number;
  syllable_fallback_rate: number | null;
  latency: {
    median_ms: number | null;
    mean_ms: number | null;
    measured: number;
    flagged: number;
    caveat: string;
  };
  low_data: boolean;
}

export interface GameReport {
  session_id: number;
  game_status: GameView["game_status"];
  scenario: { title: string; goal: string };
  game_master: string;
  tts_engine: string;
  player_turns_used: number;
  max_player_turns: number;
  analysis: { done: number; pending: number; failed: number; skipped: number };
  partial: boolean;
  threshold_ms: number;
  language: Language;
  language_caveat: string | null;
  metrics: DialogueMetrics;
  script: (ReportGmLine | ReportPlayerLine)[];
}

/** An HTTP error from the game routes. `retryable` means the server kept the turn and
 * `advanceGame` can ask again without a new recording. */
export class GameError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public retryable: boolean,
  ) {
    super(message);
  }
}

async function parse<T>(resp: Response): Promise<T> {
  if (resp.ok) return resp.json();
  const body = await resp.json().catch(() => null);
  const detail = body?.detail;
  if (detail && typeof detail === "object")
    throw new GameError(resp.status, detail.code, detail.message, Boolean(detail.retryable));
  throw new GameError(resp.status, "error", typeof detail === "string" ? detail : "", false);
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export async function getGameStatus(): Promise<GameStatus> {
  return parse(await fetch("/api/game/status"));
}

export async function listScenarios(language: Language): Promise<Scenario[]> {
  return parse(await fetch(`/api/scenarios?language=${language}`));
}

export async function startGame(scenarioId: number): Promise<GameView> {
  return parse(await fetch("/api/game", json({ scenario_id: scenarioId })));
}

export async function submitTurn(
  sessionId: number,
  wav: Blob,
  captureSettings: MediaTrackSettings,
  turnMeta: { pre_record_gap_ms: number | null; replay_count: number },
): Promise<GameView> {
  const form = new FormData();
  form.append("audio", wav, "turn.wav");
  form.append("capture_meta", JSON.stringify(captureSettings));
  form.append("turn_meta", JSON.stringify(turnMeta));
  return parse(await fetch(`/api/game/${sessionId}/turns`, { method: "POST", body: form }));
}

export async function advanceGame(sessionId: number): Promise<GameView> {
  return parse(await fetch(`/api/game/${sessionId}/advance`, { method: "POST" }));
}

export async function endGame(sessionId: number): Promise<void> {
  await parse(await fetch(`/api/game/${sessionId}/end`, { method: "POST" }));
}

export async function getGameReport(sessionId: number, thresholdMs?: number): Promise<GameReport> {
  const q = thresholdMs !== undefined ? `?threshold_ms=${thresholdMs}` : "";
  return parse(await fetch(`/api/game/${sessionId}/report${q}`));
}

export interface ScenarioDraft {
  title: string;
  language: Language;
  setting: string;
  player_role: string;
  goal: string;
  characters: { id: string; name: string; description: string; voice_slot: string }[];
  max_player_turns: number;
}

export async function createScenario(draft: ScenarioDraft): Promise<{ id: number }> {
  return parse(await fetch("/api/scenarios", json(draft)));
}

/** A character id the game master can use as a speaker: a lowercase slug from the name. */
export function characterId(name: string, index: number): string {
  const slug = name
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 24);
  const safe = /^[a-z]/.test(slug) ? slug : `c${index + 1}_${slug}`;
  return safe === "narrator" ? "narrator_character" : safe;
}
