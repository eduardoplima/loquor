/** The game's turn loop as a pure reducer. An event that does not fit the current phase
 * returns the same state object, so callers can tell nothing happened. */

export type GamePhase =
  | "idle" // choosing a scenario
  | "starting" // waiting for the opening
  | "narrating" // lines are playing; the microphone is closed to them
  | "awaiting" // the player's move
  | "recording"
  | "thinking" // upload, transcription, game master, voices
  | "ended"
  | "error";

export interface GameState {
  phase: GamePhase;
  /** The scene is over on the server; the closing lines may still be playing. */
  ended: boolean;
  /** Where a retry goes back to after an error. */
  resume: "idle" | "awaiting" | "thinking";
}

export type GameEvent =
  | { type: "START" }
  | { type: "REPLY_READY"; ended: boolean }
  | { type: "PLAYBACK_DONE" }
  | { type: "REPLAY" }
  | { type: "TAP_RECORD" }
  | { type: "TAP_STOP" }
  | { type: "NO_SPEECH" }
  /** `resume` overrides where a retry returns to, for failures that cannot be retried. */
  | { type: "FAIL"; resume?: GameState["resume"] }
  | { type: "RETRY" }
  | { type: "QUIT" }
  | { type: "RESET" };

export const initialGameState: GameState = { phase: "idle", ended: false, resume: "idle" };

export function transition(state: GameState, event: GameEvent): GameState {
  const to = (phase: GamePhase, extra: Partial<GameState> = {}): GameState => ({
    ...state,
    phase,
    ...extra,
  });
  const { phase } = state;

  if (event.type === "QUIT")
    return phase === "idle" || phase === "ended" ? state : to("ended", { ended: true });
  if (event.type === "RESET") return phase === "ended" ? initialGameState : state;

  switch (phase) {
    case "idle":
      return event.type === "START" ? to("starting") : state;
    case "starting":
      if (event.type === "REPLY_READY") return to("narrating", { ended: event.ended });
      return event.type === "FAIL" ? to("error", { resume: "idle" }) : state;
    case "narrating":
      if (event.type === "PLAYBACK_DONE") return to(state.ended ? "ended" : "awaiting");
      return state;
    case "awaiting":
      if (event.type === "REPLAY") return to("narrating");
      return event.type === "TAP_RECORD" ? to("recording") : state;
    case "recording":
      if (event.type === "TAP_STOP") return to("thinking");
      return event.type === "FAIL" ? to("error", { resume: "awaiting" }) : state;
    case "thinking":
      if (event.type === "REPLY_READY") return to("narrating", { ended: event.ended });
      if (event.type === "NO_SPEECH") return to("awaiting");
      return event.type === "FAIL"
        ? to("error", { resume: event.resume ?? "thinking" })
        : state;
    case "ended":
      return event.type === "REPLAY" ? to("narrating") : state;
    case "error":
      return event.type === "RETRY" ? to(state.resume) : state;
  }
}
