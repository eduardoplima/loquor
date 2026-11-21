import { describe, expect, it } from "vitest";
import {
  initialRehearsalState,
  transition,
  type RehearsalEvent,
  type RehearsalState,
} from "./rehearsalPhase";

const run = (events: RehearsalEvent[], from: RehearsalState = initialRehearsalState) =>
  events.reduce(transition, from);

const recording = run([{ type: "LOADED", totalSlides: 3 }, { type: "START" }]);

describe("rehearsal phase machine", () => {
  it("loads, then starts on slide 1 part 1", () => {
    const ready = transition(initialRehearsalState, { type: "LOADED", totalSlides: 3 });
    expect(ready).toMatchObject({ phase: "ready", totalSlides: 3 });
    expect(transition(ready, { type: "START" })).toMatchObject({
      phase: "recording", slide: 1, part: 1,
    });
  });

  it("ignores events that do not fit", () => {
    expect(transition(initialRehearsalState, { type: "START" })).toBe(initialRehearsalState);
    expect(transition(recording, { type: "LOADED", totalSlides: 9 })).toBe(recording);
    expect(transition(recording, { type: "FINISHED" })).toBe(recording);
    expect(transition(recording, { type: "RESUME" })).toBe(recording);
  });

  it("advances a slide and resets the part", () => {
    const resumed = run([{ type: "PAUSE" }, { type: "RESUME" }], recording);
    expect(resumed.part).toBe(2);
    expect(transition(resumed, { type: "NEXT" })).toMatchObject({
      phase: "recording", slide: 2, part: 1,
    });
  });

  it("finishes after NEXT on the last slide", () => {
    const last = run([{ type: "NEXT" }, { type: "NEXT" }], recording);
    expect(last.slide).toBe(3);
    expect(transition(last, { type: "NEXT" }).phase).toBe("finishing");
  });

  it("pauses and resumes with part + 1", () => {
    const paused = transition(recording, { type: "PAUSE" });
    expect(paused.phase).toBe("paused");
    expect(transition(paused, { type: "RESUME" })).toMatchObject({ phase: "recording", part: 2 });
  });

  it("finishes from recording or paused, then is done", () => {
    const paused = transition(recording, { type: "PAUSE" });
    for (const from of [recording, paused]) {
      const finishing = transition(from, { type: "FINISH" });
      expect(finishing.phase).toBe("finishing");
      expect(transition(finishing, { type: "FINISHED" }).phase).toBe("done");
    }
  });

  it("fails from any non-idle phase, carrying the error", () => {
    const failed = transition(recording, { type: "FAIL", error: "boom" });
    expect(failed).toMatchObject({ phase: "error", error: "boom" });
    expect(transition(initialRehearsalState, { type: "FAIL", error: "x" })).toBe(
      initialRehearsalState,
    );
  });

  it("resets from any phase", () => {
    const failed = transition(recording, { type: "FAIL", error: "boom" });
    expect(transition(failed, { type: "RESET" })).toEqual(initialRehearsalState);
    expect(transition(recording, { type: "RESET" })).toEqual(initialRehearsalState);
  });

  it("pauses into editing and back", () => {
    const paused = transition(recording, { type: "PAUSE" });
    const editing = transition(paused, { type: "EDIT" });
    expect(editing).toMatchObject({ phase: "editing", slide: 1, part: 1 });
    expect(transition(editing, { type: "RESUME" })).toBe(editing);
    expect(transition(editing, { type: "FINISH" })).toBe(editing);
    expect(transition(editing, { type: "NEXT" })).toBe(editing);
    expect(transition(editing, { type: "EDIT_DONE" })).toMatchObject({ phase: "paused", part: 1 });
    expect(transition(recording, { type: "EDIT" })).toBe(recording);
  });

  it("a single-slide take starts on that slide and its next finishes", () => {
    const ready = transition(initialRehearsalState, { type: "LOADED", totalSlides: 3 });
    const take = transition(ready, { type: "START", slide: 2 });
    expect(take).toMatchObject({ phase: "recording", slide: 2, part: 1, single: true });
    expect(transition(take, { type: "NEXT" })).toMatchObject({ phase: "finishing", slide: 2 });
    const resumed = run([{ type: "PAUSE" }, { type: "RESUME" }], take);
    expect(resumed).toMatchObject({ phase: "recording", slide: 2, part: 2, single: true });
    // a whole run is not single, and RESET forgets the scope
    expect(recording.single).toBe(false);
    expect(transition(take, { type: "RESET" }).single).toBe(false);
  });
});
