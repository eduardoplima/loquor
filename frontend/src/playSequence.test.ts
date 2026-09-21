import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { playSequence, stopPlayback } from "./wordPlayback";

class FakeAudio {
  static instances: FakeAudio[] = [];
  src = "";
  ended = false;
  played: string[] = [];
  onended: (() => void) | null = null;
  onerror: (() => void) | null = null;
  pause = vi.fn();
  play = vi.fn(() => {
    this.ended = false;
    this.played.push(this.src);
    return Promise.resolve();
  });
  constructor() {
    FakeAudio.instances.push(this);
  }
  finish(): void {
    this.ended = true;
    this.onended?.();
  }
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

beforeEach(() => {
  FakeAudio.instances = [];
  vi.stubGlobal("Audio", FakeAudio);
  vi.stubGlobal("document", { querySelectorAll: () => [] });
});
afterEach(() => {
  stopPlayback();
  vi.unstubAllGlobals();
});

it("plays the lines in order on one element and reports a natural finish", async () => {
  const segments: number[] = [];
  const done = vi.fn();
  playSequence(["/a.wav", "/b.wav", "/c.wav"], { onSegment: (i) => segments.push(i), onDone: done });
  const audio = FakeAudio.instances[0];
  for (let i = 0; i < 3; i++) {
    expect(done).not.toHaveBeenCalled();
    audio.finish();
    await settle();
  }
  expect(FakeAudio.instances).toHaveLength(1); // one element keeps the browser's autoplay unlock
  expect(audio.played).toEqual(["/a.wav", "/b.wav", "/c.wav"]);
  expect(segments).toEqual([0, 1, 2]);
  expect(done).toHaveBeenCalledExactlyOnceWith("finished");
});

it("stops at an interruption and says so", async () => {
  const done = vi.fn();
  playSequence(["/a.wav", "/b.wav"], { onSegment: () => {}, onDone: done });
  stopPlayback();
  await settle();
  expect(FakeAudio.instances[0].played).toEqual(["/a.wav"]);
  expect(done).toHaveBeenCalledExactlyOnceWith("interrupted");
});

it("reports a line that would not play", async () => {
  const done = vi.fn();
  playSequence(["/a.wav", "/b.wav"], { onSegment: () => {}, onDone: done });
  FakeAudio.instances[0].onerror?.();
  await settle();
  expect(FakeAudio.instances[0].played).toEqual(["/a.wav"]);
  expect(done).toHaveBeenCalledExactlyOnceWith("failed");
});

it("finishes at once when there is nothing to play", () => {
  const done = vi.fn();
  playSequence([], { onSegment: () => {}, onDone: done });
  expect(done).toHaveBeenCalledExactlyOnceWith("finished");
});
