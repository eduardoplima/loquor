import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ThinkingSound } from "./thinkingSound";

class FakeGain {
  gain = { value: 0, setValueAtTime: vi.fn(), linearRampToValueAtTime: vi.fn() };
  connect = vi.fn();
}
class FakeOsc {
  frequency = { value: 0 };
  type = "sine";
  connect = vi.fn();
  start = vi.fn();
  stop = vi.fn();
}
class FakeContext {
  static instances: FakeContext[] = [];
  currentTime = 0;
  destination = {};
  state = "running";
  closed = false;
  oscillators: FakeOsc[] = [];
  constructor() {
    FakeContext.instances.push(this);
  }
  createGain = () => new FakeGain();
  createOscillator = () => {
    const osc = new FakeOsc();
    this.oscillators.push(osc);
    return osc;
  };
  close = vi.fn(async () => {
    this.closed = true;
  });
}

beforeEach(() => {
  FakeContext.instances = [];
  vi.useFakeTimers();
  vi.stubGlobal("AudioContext", FakeContext);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("ticks quietly while thinking and stops cleanly", () => {
  const sound = new ThinkingSound();
  sound.start();
  vi.advanceTimersByTime(3000);
  const context = FakeContext.instances[0];
  expect(context.oscillators.length).toBeGreaterThanOrEqual(2); // one tick per interval
  sound.stop();
  const count = context.oscillators.length;
  vi.advanceTimersByTime(3000);
  expect(context.oscillators.length).toBe(count); // no more ticks after stop
  expect(context.closed).toBe(true);
});

it("is a no-op when the browser has no audio context or the user prefers less motion", () => {
  vi.stubGlobal("AudioContext", undefined);
  const silent = new ThinkingSound();
  silent.start();
  vi.advanceTimersByTime(2000);
  silent.stop();
  expect(FakeContext.instances).toHaveLength(0);

  vi.stubGlobal("AudioContext", FakeContext);
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  const reduced = new ThinkingSound();
  reduced.start();
  vi.advanceTimersByTime(2000);
  reduced.stop();
  expect(FakeContext.instances).toHaveLength(0);
});

it("starting twice does not double the ticks", () => {
  const sound = new ThinkingSound();
  sound.start();
  sound.start();
  vi.advanceTimersByTime(3000);
  expect(FakeContext.instances).toHaveLength(1);
  const count = FakeContext.instances[0].oscillators.length;
  sound.stop();
  expect(count).toBeLessThanOrEqual(4);
});
