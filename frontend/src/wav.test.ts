import { describe, expect, test } from "vitest";
import { encodeWav } from "./wav";

function view(buf: ArrayBuffer): DataView {
  return new DataView(buf);
}

describe("encodeWav", () => {
  test("produces a valid 16-bit mono PCM RIFF header", () => {
    const samples = new Float32Array([0, 0.5, -0.5, 1]);
    const buf = encodeWav(samples, 48000);
    const v = view(buf);

    expect(String.fromCharCode(v.getUint8(0), v.getUint8(1), v.getUint8(2), v.getUint8(3))).toBe(
      "RIFF",
    );
    expect(String.fromCharCode(v.getUint8(8), v.getUint8(9), v.getUint8(10), v.getUint8(11))).toBe(
      "WAVE",
    );
    expect(v.getUint16(20, true)).toBe(1); // PCM format
    expect(v.getUint16(22, true)).toBe(1); // mono
    expect(v.getUint32(24, true)).toBe(48000); // sample rate
    expect(v.getUint16(34, true)).toBe(16); // bits per sample
    expect(v.getUint32(40, true)).toBe(samples.length * 2); // data chunk size
    expect(buf.byteLength).toBe(44 + samples.length * 2);
  });

  test("converts float samples to int16 with clipping", () => {
    const samples = new Float32Array([0, 1, -1, 1.5, -1.5]);
    const v = view(encodeWav(samples, 16000));

    expect(v.getInt16(44, true)).toBe(0);
    expect(v.getInt16(46, true)).toBe(32767);
    expect(v.getInt16(48, true)).toBe(-32768);
    expect(v.getInt16(50, true)).toBe(32767); // clipped
    expect(v.getInt16(52, true)).toBe(-32768); // clipped
  });
});
