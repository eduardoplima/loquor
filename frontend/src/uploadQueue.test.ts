import { describe, expect, it } from "vitest";
import { UploadQueue, type QueueItem, type UploadItem } from "./uploadQueue";

const item = (slide: number, part = 1): UploadItem => ({
  slide,
  part,
  blob: new Blob([]),
  startedMs: null,
  endedMs: null,
});

const label = (i: UploadItem) => `${i.slide}.${i.part}`;

describe("UploadQueue", () => {
  it("sends in order", async () => {
    const sent: string[] = [];
    const queue = new UploadQueue(
      async (i) => {
        // The first item takes longer: a concurrent queue would reorder.
        await new Promise((r) => setTimeout(r, i.slide === 1 ? 5 : 0));
        sent.push(label(i));
      },
      { delayMs: 0 },
    );
    queue.push(item(1));
    queue.push(item(2));
    queue.push(item(2, 2));
    const { failed } = await queue.drain();
    expect(sent).toEqual(["1.1", "2.1", "2.2"]);
    expect(failed).toEqual([]);
  });

  it("retries a failed upload and keeps order", async () => {
    const attempts: string[] = [];
    let failedOnce = false;
    const queue = new UploadQueue(
      async (i) => {
        attempts.push(label(i));
        if (i.slide === 1 && !failedOnce) {
          failedOnce = true;
          throw new Error("network");
        }
      },
      { retries: 3, delayMs: 0 },
    );
    queue.push(item(1));
    queue.push(item(2));
    const { failed } = await queue.drain();
    expect(attempts).toEqual(["1.1", "1.1", "2.1"]);
    expect(failed).toEqual([]);
  });

  it("drain reports items that exhausted retries", async () => {
    const attempts: string[] = [];
    const queue = new UploadQueue(
      async (i) => {
        attempts.push(label(i));
        if (i.slide === 2) throw new Error("server down");
      },
      { retries: 2, delayMs: 0 },
    );
    queue.push(item(1));
    queue.push(item(2));
    queue.push(item(3));
    const { failed } = await queue.drain();
    expect(failed.map(label)).toEqual(["2.1"]);
    // 1 try + 2 retries in the queue, then one more inside drain().
    expect(attempts.filter((a) => a === "2.1")).toHaveLength(4);
    expect(attempts.indexOf("3.1")).toBeLessThan(attempts.lastIndexOf("2.1"));
  });

  it("drain recovers a failed item that succeeds on its last chance", async () => {
    let calls = 0;
    const queue = new UploadQueue(
      async () => {
        calls += 1;
        if (calls <= 2) throw new Error("flaky");
      },
      { retries: 1, delayMs: 0 },
    );
    queue.push(item(1));
    const { failed } = await queue.drain();
    expect(failed).toEqual([]);
    expect(calls).toBe(3);
  });

  it("onStatus reports pending and failed counts", async () => {
    const seen: [number, number][] = [];
    const queue = new UploadQueue(
      async (i) => {
        if (i.slide === 2) throw new Error("nope");
      },
      { retries: 0, delayMs: 0 },
    );
    queue.onStatus = (pending, failed) => seen.push([pending, failed]);
    queue.push(item(1));
    queue.push(item(2));
    await queue.drain();
    expect(seen[0]).toEqual([1, 0]);
    expect(seen).toContainEqual([2, 0]);
    expect(seen).toContainEqual([0, 1]);
    expect(seen[seen.length - 1]).toEqual([0, 1]);
  });

  it("gives up at once on a non-retryable error, even in drain", async () => {
    const attempts: string[] = [];
    const queue = new UploadQueue(
      async (i) => {
        attempts.push(label(i));
        if (i.slide === 1) throw new Error("permanent");
      },
      { retries: 3, delayMs: 0, isRetryable: (e) => !(e instanceof Error && e.message === "permanent") },
    );
    queue.push(item(1));
    queue.push(item(2));
    const { failed } = await queue.drain();
    expect(failed.map(label)).toEqual(["1.1"]);
    expect(attempts).toEqual(["1.1", "2.1"]);
  });

  it("onStatus carries the last error's message", async () => {
    let last: string | null = null;
    const queue = new UploadQueue(
      async () => {
        throw new Error("A sessão não está gravando.");
      },
      { retries: 0, delayMs: 0, isRetryable: () => false },
    );
    queue.onStatus = (_pending, _failed, lastError) => (last = lastError);
    queue.push(item(1));
    await queue.drain();
    expect(last).toBe("A sessão não está gravando.");
  });

  it("drain on an empty queue resolves at once", async () => {
    const queue = new UploadQueue(async () => {}, { delayMs: 0 });
    expect(await queue.drain()).toEqual({ failed: [] });
  });

  it("carries edits in order with the parts", async () => {
    const sent: string[] = [];
    const queue = new UploadQueue<QueueItem>(
      async (i) => {
        sent.push(i.kind === "edit" ? `e${i.slide}.${i.part}` : `s${i.slide}.${i.part}`);
      },
      { delayMs: 0 },
    );
    queue.push({ kind: "segment", ...item(1) });
    queue.push({ kind: "edit", slide: 1, part: 1, elapsedMs: 10, text: "x" });
    queue.push({ kind: "segment", ...item(1, 2) });
    const { failed } = await queue.drain();
    expect(sent).toEqual(["s1.1", "e1.1", "s1.2"]);
    expect(failed).toEqual([]);
  });
});
