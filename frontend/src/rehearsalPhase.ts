/** The rehearsal's slide-by-slide recording as a pure reducer. An event that does not fit
 * the current phase returns the same state object, so callers can tell nothing happened. */

export type RehearsalPhase =
  | "idle" // deck not loaded yet
  | "ready"
  | "recording"
  | "paused"
  | "editing" // script being edited while paused; no recording
  | "finishing" // last segment uploading, report being built
  | "done"
  | "error";

export interface RehearsalState {
  phase: RehearsalPhase;
  slide: number;
  /** Segment within the slide; a pause and resume starts the next part. */
  part: number;
  totalSlides: number;
  /** A take of one slide alone: its NEXT finishes the take. */
  single: boolean;
  error: string | null;
}

export type RehearsalEvent =
  | { type: "LOADED"; totalSlides: number }
  | { type: "START"; slide?: number } // with `slide`: a take of that slide alone
  | { type: "NEXT" }
  | { type: "PAUSE" }
  | { type: "RESUME" }
  | { type: "EDIT" }
  | { type: "EDIT_DONE" }
  | { type: "FINISH" }
  | { type: "FINISHED" }
  | { type: "FAIL"; error: string }
  | { type: "RESET" };

export const initialRehearsalState: RehearsalState = {
  phase: "idle",
  slide: 0,
  part: 0,
  totalSlides: 0,
  single: false,
  error: null,
};

export function transition(state: RehearsalState, event: RehearsalEvent): RehearsalState {
  const { phase } = state;

  if (event.type === "RESET") return initialRehearsalState;
  if (event.type === "FAIL")
    return phase === "idle" ? state : { ...state, phase: "error", error: event.error };

  switch (phase) {
    case "idle":
      return event.type === "LOADED"
        ? { ...state, phase: "ready", totalSlides: event.totalSlides }
        : state;
    case "ready":
      return event.type === "START"
        ? { ...state, phase: "recording", slide: event.slide ?? 1, part: 1, single: event.slide !== undefined }
        : state;
    case "recording":
      if (event.type === "NEXT")
        return state.single || state.slide === state.totalSlides
          ? { ...state, phase: "finishing" }
          : { ...state, slide: state.slide + 1, part: 1 };
      if (event.type === "PAUSE") return { ...state, phase: "paused" };
      return event.type === "FINISH" ? { ...state, phase: "finishing" } : state;
    case "paused":
      if (event.type === "RESUME") return { ...state, phase: "recording", part: state.part + 1 };
      if (event.type === "EDIT") return { ...state, phase: "editing" };
      return event.type === "FINISH" ? { ...state, phase: "finishing" } : state;
    case "editing":
      return event.type === "EDIT_DONE" ? { ...state, phase: "paused" } : state;
    case "finishing":
      return event.type === "FINISHED" ? { ...state, phase: "done" } : state;
    case "done":
    case "error":
      return state;
  }
}
