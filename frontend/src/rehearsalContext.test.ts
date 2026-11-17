import { afterEach, describe, expect, it, vi } from "vitest";
import { RehearsalError } from "./rehearsalApi";
import { DEFAULT_PACE_WPM, jurixRehearsalContext, PT_CONTEXT } from "./rehearsalContext";
import { REHEARSAL_ROLES, rehearsalMarkup } from "./rehearsal";

const reply = (status: number, body: unknown) =>
  vi.fn(async () => new Response(JSON.stringify(body), { status }));

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("PT_CONTEXT", () => {
  it("is the defence rehearsal: Portuguese, /api/rehearsal, #rehearsal, 120 wpm", () => {
    expect(PT_CONTEXT.lang).toBe("pt-BR");
    expect(PT_CONTEXT.api.base).toBe("/api/rehearsal");
    expect(PT_CONTEXT.api.downloadUrl).toBe("/api/rehearsal/script/download");
    expect(PT_CONTEXT.hashes.home).toBe("#rehearsal");
    expect(PT_CONTEXT.paceWpm).toBe(120);
  });
});

describe("jurixRehearsalContext", () => {
  const ctx = jurixRehearsalContext("pitch-1");

  it("is English, under the script's own routes and hashes, at the scripts' pace", () => {
    expect(ctx.lang).toBe("en");
    expect(ctx.text.start).toBe("Start");
    expect(ctx.paceWpm).toBe(DEFAULT_PACE_WPM);
    expect(ctx.api.downloadUrl).toBe("/api/jurix/rehearsal/pitch-1/script/download");
    expect(ctx.api.segmentAudioUrl(3, 4)).toBe("/api/jurix/rehearsal/pitch-1/sessions/3/segments/4/audio");
    expect(ctx.hashes.report(3)).toBe("#jurix-rehearsal-report=pitch-1:3");
  });

  it("matches the English backend messages, not the Portuguese ones", () => {
    expect(ctx.api.isDuplicateSegment(409, "segment already received")).toBe(true);
    expect(ctx.api.isDuplicateSegment(409, "segmento já recebido")).toBe(false);
    expect(ctx.api.isAlreadyFinished(409, "The session is not recording.")).toBe(true);
    expect(ctx.api.isSameText(409, "same as the current text")).toBe(true);
    expect(ctx.api.isSameText(409, "texto igual ao atual")).toBe(false);
  });

  it("calls the script's routes", async () => {
    const fetch = reply(200, { title: "t", slides: [], checkpoints: [], total_target_s: 0 });
    vi.stubGlobal("fetch", fetch);
    await ctx.api.getScript();
    expect((fetch.mock.calls[0] as unknown as [string])[0]).toBe("/api/jurix/rehearsal/pitch-1/script");
  });

  it("treats an English duplicate as an upload already done", async () => {
    vi.stubGlobal("fetch", reply(409, { detail: "segment already received" }));
    const meta = { slide_n: 1, part: 1, client_started_ms: null, client_ended_ms: null };
    expect(await ctx.api.uploadSegment(1, new Blob(), {}, meta)).toBeNull();
  });

  it("passes a 409 from the unavailable content through as a RehearsalError", async () => {
    vi.stubGlobal("fetch", reply(409, { detail: "The JURIX content has lint errors; fix them first." }));
    await expect(ctx.api.getScript()).rejects.toEqual(
      new RehearsalError(409, "The JURIX content has lint errors; fix them first."),
    );
  });
});

describe("rehearsalMarkup", () => {
  it("has every role the view looks up, no ids, and the instance's links and copy", () => {
    const ctx = jurixRehearsalContext("talk");
    const html = rehearsalMarkup(ctx);
    for (const role of REHEARSAL_ROLES) expect(html).toContain(`data-r="${role}"`);
    expect(html).not.toMatch(/\sid="/);
    expect(html).toContain('href="#jurix-rehearsal-script=talk"');
    expect(html).toContain('href="/api/jurix/rehearsal/talk/script/download"');
    expect(html).toContain("<kbd>Space</kbd>");
  });
});
