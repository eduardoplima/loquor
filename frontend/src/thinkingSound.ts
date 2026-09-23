/** A soft tick every second while the game master is thinking, so a ten-second wait sounds
 * like waiting and not like a hang. Synthesised on the spot: no file, no network. Silent
 * when the browser has no audio context or the user asked for less motion. */

const INTERVAL_MS = 1000;
const TICK_HZ = 660;
const TICK_SECONDS = 0.06;
const TICK_GAIN = 0.05;

export class ThinkingSound {
  private context: AudioContext | null = null;
  private timer: number | undefined;

  start(): void {
    if (this.timer !== undefined) return;
    if (typeof AudioContext === "undefined") return;
    if (typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches)
      return;
    this.context = new AudioContext();
    this.tick();
    this.timer = setInterval(() => this.tick(), INTERVAL_MS) as unknown as number;
  }

  stop(): void {
    if (this.timer !== undefined) clearInterval(this.timer);
    this.timer = undefined;
    const context = this.context;
    this.context = null;
    if (context && context.state !== "closed") void context.close();
  }

  private tick(): void {
    const context = this.context;
    if (!context) return;
    const gain = context.createGain();
    const now = context.currentTime;
    gain.gain.setValueAtTime(TICK_GAIN, now);
    gain.gain.linearRampToValueAtTime(0, now + TICK_SECONDS);
    gain.connect(context.destination);
    const osc = context.createOscillator();
    osc.type = "sine";
    osc.frequency.value = TICK_HZ;
    osc.connect(gain);
    osc.start(now);
    osc.stop(now + TICK_SECONDS);
  }
}
