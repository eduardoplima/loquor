import { describe, expect, it } from "vitest";
import { initialGameState, transition, type GameEvent, type GameState } from "./gamePhase";

const run = (events: GameEvent[], from: GameState = initialGameState) =>
  events.reduce(transition, from);

describe("game phase machine", () => {
  it("walks one full turn", () => {
    const phases: string[] = [];
    let state = initialGameState;
    for (const event of [
      { type: "START" },
      { type: "REPLY_READY", ended: false },
      { type: "PLAYBACK_DONE" },
      { type: "TAP_RECORD" },
      { type: "TAP_STOP" },
      { type: "REPLY_READY", ended: false },
      { type: "PLAYBACK_DONE" },
    ] as GameEvent[]) {
      state = transition(state, event);
      phases.push(state.phase);
    }
    expect(phases).toEqual([
      "starting", "narrating", "awaiting", "recording", "thinking", "narrating", "awaiting",
    ]);
  });

  it("plays the closing lines before the game is shown as over", () => {
    const closing = run([
      { type: "START" }, { type: "REPLY_READY", ended: false }, { type: "PLAYBACK_DONE" },
      { type: "TAP_RECORD" }, { type: "TAP_STOP" }, { type: "REPLY_READY", ended: true },
    ]);
    expect(closing.phase).toBe("narrating");
    expect(transition(closing, { type: "PLAYBACK_DONE" }).phase).toBe("ended");
  });

  it("cannot record while a line is playing, so the voices never bleed into the take", () => {
    const narrating = run([{ type: "START" }, { type: "REPLY_READY", ended: false }]);
    expect(transition(narrating, { type: "TAP_RECORD" })).toBe(narrating);
  });

  it("ignores a second stop", () => {
    const thinking = run([
      { type: "START" }, { type: "REPLY_READY", ended: false }, { type: "PLAYBACK_DONE" },
      { type: "TAP_RECORD" }, { type: "TAP_STOP" },
    ]);
    expect(transition(thinking, { type: "TAP_STOP" })).toBe(thinking);
  });

  it("replays the last line only while waiting for the player, or after the end", () => {
    const awaiting = run([
      { type: "START" }, { type: "REPLY_READY", ended: false }, { type: "PLAYBACK_DONE" },
    ]);
    expect(transition(awaiting, { type: "REPLAY" }).phase).toBe("narrating");
    const recording = transition(awaiting, { type: "TAP_RECORD" });
    expect(transition(recording, { type: "REPLAY" })).toBe(recording);
    const ended = run([{ type: "QUIT" }], awaiting);
    const replaying = transition(ended, { type: "REPLAY" });
    expect(replaying.phase).toBe("narrating");
    expect(transition(replaying, { type: "PLAYBACK_DONE" }).phase).toBe("ended");
  });

  it("returns to the microphone when nothing was heard", () => {
    const thinking = run([
      { type: "START" }, { type: "REPLY_READY", ended: false }, { type: "PLAYBACK_DONE" },
      { type: "TAP_RECORD" }, { type: "TAP_STOP" },
    ]);
    expect(transition(thinking, { type: "NO_SPEECH" }).phase).toBe("awaiting");
  });

  it("retries a failed reply without asking for the recording again", () => {
    const failed = run([
      { type: "START" }, { type: "REPLY_READY", ended: false }, { type: "PLAYBACK_DONE" },
      { type: "TAP_RECORD" }, { type: "TAP_STOP" }, { type: "FAIL" },
    ]);
    expect(failed).toMatchObject({ phase: "error", resume: "thinking" });
    expect(transition(failed, { type: "RETRY" }).phase).toBe("thinking");
  });

  it("goes back to the microphone when the failed reply cannot be retried", () => {
    const failed = run([
      { type: "START" }, { type: "REPLY_READY", ended: false }, { type: "PLAYBACK_DONE" },
      { type: "TAP_RECORD" }, { type: "TAP_STOP" }, { type: "FAIL", resume: "awaiting" },
    ]);
    expect(transition(failed, { type: "RETRY" }).phase).toBe("awaiting");
  });

  it("goes back to the scenario picker when the game could not start", () => {
    const failed = run([{ type: "START" }, { type: "FAIL" }]);
    expect(failed).toMatchObject({ phase: "error", resume: "idle" });
    expect(transition(failed, { type: "RETRY" }).phase).toBe("idle");
  });

  it("returns to waiting when the microphone fails", () => {
    const failed = run([
      { type: "START" }, { type: "REPLY_READY", ended: false }, { type: "PLAYBACK_DONE" },
      { type: "TAP_RECORD" }, { type: "FAIL" },
    ]);
    expect(transition(failed, { type: "RETRY" }).phase).toBe("awaiting");
  });

  it("can be quit from any point in a game, and reset afterwards", () => {
    for (const events of [
      [{ type: "START" }],
      [{ type: "START" }, { type: "REPLY_READY", ended: false }],
      [{ type: "START" }, { type: "REPLY_READY", ended: false }, { type: "PLAYBACK_DONE" },
       { type: "TAP_RECORD" }],
    ] as GameEvent[][]) {
      const ended = transition(run(events), { type: "QUIT" });
      expect(ended.phase).toBe("ended");
      expect(transition(ended, { type: "RESET" })).toEqual(initialGameState);
    }
    expect(transition(initialGameState, { type: "QUIT" })).toBe(initialGameState);
  });
});
