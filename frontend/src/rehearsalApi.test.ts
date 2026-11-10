import { afterEach, describe, expect, it, vi } from "vitest";
import { isDuplicateSegment, uploadSegment } from "./rehearsalApi";

const meta = { slide_n: 3, part: 2, client_started_ms: 10, client_ended_ms: 20 };

const reply = (status: number, body: unknown) =>
  vi.fn(async () => new Response(JSON.stringify(body), { status }));

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("isDuplicateSegment", () => {
  it("is a 409 carrying the server's duplicate message", () => {
    expect(isDuplicateSegment(409, "segmento já recebido")).toBe(true);
  });

  it("is not any other conflict or status", () => {
    expect(isDuplicateSegment(409, "A sessão não está gravando.")).toBe(false);
    expect(isDuplicateSegment(500, "segmento já recebido")).toBe(false);
    expect(isDuplicateSegment(409, undefined)).toBe(false);
  });
});

describe("uploadSegment", () => {
  it("sends the client's part in segment_meta", async () => {
    const fetch = reply(201, { segment_id: 7, slide_n: 3, part: 2 });
    vi.stubGlobal("fetch", fetch);
    await uploadSegment(1, new Blob([]), {}, meta);
    const form = (fetch.mock.calls[0] as unknown as [string, RequestInit])[1].body as FormData;
    expect(JSON.parse(String(form.get("segment_meta")))).toEqual(meta);
  });

  it("treats a resend of a stored part as success", async () => {
    vi.stubGlobal("fetch", reply(409, { detail: "segmento já recebido" }));
    await expect(uploadSegment(1, new Blob([]), {}, meta)).resolves.toBeNull();
  });

  it("still fails on any other conflict", async () => {
    vi.stubGlobal("fetch", reply(409, { detail: "A sessão não está gravando." }));
    await expect(uploadSegment(1, new Blob([]), {}, meta)).rejects.toThrow("não está gravando");
  });
});
