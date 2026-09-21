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

export async function getGameReport(sessionId: number): Promise<GameReport> {
  return parse(await fetch(`/api/game/${sessionId}/report`));
}
