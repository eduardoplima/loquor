import { describe, expect, it } from "vitest";
import { PcmRecorder } from "./recorder";

class FakeRecorder extends PcmRecorder {
  push(chunk: Float32Array): void {
    this.pushChunk(chunk);
  }
  protected override started(): boolean {
    return true;
  }
}

describe("PcmRecorder.cut", () => {
  it("encodes what was captured and keeps recording", () => {
    const rec = new FakeRecorder();
    rec.push(new Float32Array(100));
    rec.push(new Float32Array(50));
    const blob = rec.cut();
    expect(blob.type).toBe("audio/wav");
    expect(blob.size).toBe(44 + 2 * 150);
    expect(rec.cut().size).toBe(44);
  });

  it("throws when not started", () => {
    expect(() => new PcmRecorder().cut()).toThrow("recorder not started");
  });
});
