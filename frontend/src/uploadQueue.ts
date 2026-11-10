/** Sequential background uploads for the rehearsal: one segment at a time, in push order,
 * retried a few times before being set aside. Never blocks the caller; `drain()` is the only
 * place anything waits. DOM-free so it is testable under Node. */

export interface UploadItem {
  slide: number;
  part: number;
  blob: Blob;
  startedMs: number | null;
  endedMs: number | null;
}

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

export class UploadQueue {
  /** Called after every state change with items still to send and items given up on. */
  onStatus?: (pending: number, failed: number) => void;

  private readonly retries: number;
  private readonly delayMs: number;
  private queue: UploadItem[] = []; // head is the item in flight
  private lastChance: UploadItem[] = []; // failed items being retried once more by drain()
  private failed: UploadItem[] = [];
  private running: Promise<void> | null = null;

  constructor(
    private readonly send: (item: UploadItem) => Promise<void>,
    opts: { retries?: number; delayMs?: number } = {},
  ) {
    this.retries = opts.retries ?? 3;
    this.delayMs = opts.delayMs ?? 1000;
  }

  push(item: UploadItem): void {
    this.queue.push(item);
    this.status();
    if (!this.running) this.running = this.run();
  }

  /** Resolves when everything pushed so far has been sent or given up on. Items that
   * exhausted their retries get one more attempt here before being reported. */
  async drain(): Promise<{ failed: UploadItem[] }> {
    await this.idle();
    this.lastChance = this.failed;
    this.failed = [];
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

  private async attempt(item: UploadItem, retries: number): Promise<boolean> {
    for (let tries = 0; ; tries++) {
      try {
        await this.send(item);
        return true;
      } catch {
        if (tries >= retries) return false;
        await sleep(this.delayMs);
      }
    }
  }

  private status(): void {
    this.onStatus?.(this.queue.length + this.lastChance.length, this.failed.length);
  }
}
