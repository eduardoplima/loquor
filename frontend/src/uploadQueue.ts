/** Sequential background uploads for the rehearsal: one segment at a time, in push order,
 * retried a few times before being set aside (at once, when `isRetryable` says the error
 * would only repeat). Never blocks the caller; `drain()` is the only
 * place anything waits. DOM-free so it is testable under Node. */

export interface UploadItem {
  slide: number;
  part: number;
  blob: Blob;
  startedMs: number | null;
  endedMs: number | null;
}

export type SegmentItem = UploadItem & { kind: "segment" };
export interface EditItem {
  kind: "edit";
  slide: number;
  part: number;
  elapsedMs: number;
  text: string;
}
export type QueueItem = SegmentItem | EditItem;

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

export class UploadQueue<T = UploadItem> {
  /** Called after every state change with items still to send, items given up on, and the
   * message of the most recent failed attempt (null until one fails). */
  onStatus?: (pending: number, failed: number, lastError: string | null) => void;

  private readonly retries: number;
  private readonly delayMs: number;
  private readonly isRetryable: (error: unknown) => boolean;
  private lastError: string | null = null;
  private permanent = new Set<T>(); // failed for good: drain() does not try again
  private queue: T[] = []; // head is the item in flight
  private lastChance: T[] = []; // failed items being retried once more by drain()
  private failed: T[] = [];
  private running: Promise<void> | null = null;

  constructor(
    private readonly send: (item: T) => Promise<void>,
    opts: { retries?: number; delayMs?: number; isRetryable?: (error: unknown) => boolean } = {},
  ) {
    this.retries = opts.retries ?? 3;
    this.delayMs = opts.delayMs ?? 1000;
    this.isRetryable = opts.isRetryable ?? (() => true);
  }

  push(item: T): void {
    this.queue.push(item);
    this.status();
    if (!this.running) this.running = this.run();
  }

  /** Resolves when everything pushed so far has been sent or given up on. Items that
   * exhausted their retries get one more attempt here before being reported. */
  async drain(): Promise<{ failed: T[] }> {
    await this.idle();
    this.lastChance = this.failed.filter((item) => !this.permanent.has(item));
    this.failed = this.failed.filter((item) => this.permanent.has(item));
    while (this.lastChance.length > 0) {
      const item = this.lastChance[0];
      const ok = await this.attempt(item, 0);
      this.lastChance.shift();
      if (!ok) this.failed.push(item);
      this.status();
    }
    await this.idle();
    return { failed: [...this.failed] };
  }

  private async idle(): Promise<void> {
    while (this.running) await this.running;
  }

  private async run(): Promise<void> {
    while (this.queue.length > 0) {
      const item = this.queue[0];
      const ok = await this.attempt(item, this.retries);
      this.queue.shift();
      if (!ok) this.failed.push(item);
      this.status();
    }
    this.running = null;
  }

  private async attempt(item: T, retries: number): Promise<boolean> {
    for (let tries = 0; ; tries++) {
      try {
        await this.send(item);
        return true;
      } catch (error) {
        this.lastError = error instanceof Error && error.message ? error.message : String(error);
        if (!this.isRetryable(error)) {
          this.permanent.add(item);
          return false;
        }
        if (tries >= retries) return false;
        await sleep(this.delayMs);
      }
    }
  }

  private status(): void {
    this.onStatus?.(this.queue.length + this.lastChance.length, this.failed.length, this.lastError);
  }
}
