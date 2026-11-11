import { afterEach, describe, expect, it, vi } from "vitest";
import {
  RehearsalError,
  abandonRehearsal,
  blockBreakingLine,
  finishRehearsal,
  isAlreadyFinished,
  isDuplicateSegment,
  isRetryableUpload,
  isSameText,
  normalizeScriptText,
  reanalyzeSegment,
  saveEdit,
  saveScriptSlide,
  uploadSegment,
} from "./rehearsalApi";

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

describe("isAlreadyFinished", () => {
  it("is a 409 saying the session is no longer recording", () => {
    expect(isAlreadyFinished(409, "A sessão não está gravando.")).toBe(true);
    expect(isAlreadyFinished(409, "segmento já recebido")).toBe(false);
    expect(isAlreadyFinished(404, "A sessão não está gravando.")).toBe(false);
  });
});

describe("finishRehearsal", () => {
  it("treats a finish of an already finished session as success", async () => {
    vi.stubGlobal("fetch", reply(409, { detail: "A sessão não está gravando." }));
    await expect(finishRehearsal(1)).resolves.toBeUndefined();
  });

  it("still fails on other errors", async () => {
    vi.stubGlobal("fetch", reply(404, { detail: "session 1" }));
    await expect(finishRehearsal(1)).rejects.toThrow("session 1");
  });
});

describe("abandonRehearsal", () => {
  it("can send with keepalive, for a page that is going away", async () => {
    const fetch = reply(200, { id: 1, status: "abandoned" });
    vi.stubGlobal("fetch", fetch);
    await abandonRehearsal(1, { keepalive: true });
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/rehearsal/sessions/1/abandon");
    expect(init.keepalive).toBe(true);
  });
});

describe("reanalyzeSegment", () => {
  it("posts to the segment's reanalyze route", async () => {
    const fetch = reply(200, { segment_id: 5, analysis_status: "pending" });
    vi.stubGlobal("fetch", fetch);
    await reanalyzeSegment(2, 5);
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/rehearsal/sessions/2/segments/5/reanalyze");
    expect(init.method).toBe("POST");
  });

  it("surfaces the server's conflict", async () => {
    vi.stubGlobal("fetch", reply(409, { detail: "Só um trecho cuja análise falhou pode ser reprocessado." }));
    await expect(reanalyzeSegment(2, 5)).rejects.toThrow("reprocessado");
  });
});

describe("isRetryableUpload", () => {
  it("does not retry a client error the server will repeat", () => {
    expect(isRetryableUpload(new RehearsalError(409, "A sessão não está gravando."))).toBe(false);
    expect(isRetryableUpload(new RehearsalError(422, "invalid metadata"))).toBe(false);
    expect(isRetryableUpload(new RehearsalError(413, "grande"))).toBe(false);
  });

  it("retries server errors, timeouts and network failures", () => {
    expect(isRetryableUpload(new RehearsalError(500, "x"))).toBe(true);
    expect(isRetryableUpload(new RehearsalError(429, "x"))).toBe(true);
    expect(isRetryableUpload(new TypeError("Failed to fetch"))).toBe(true);
  });
});

describe("saveEdit", () => {
  const edit = { slide_n: 2, part: 1, elapsed_ms: 61000, text: "Novo texto." };

  it("posts the edit and returns the receipt", async () => {
    const receipt = { edit_id: 5, slide_n: 2, text: "Novo texto.", word_count: 2 };
    const fetch = reply(201, receipt);
    vi.stubGlobal("fetch", fetch);
    await expect(saveEdit(1, edit)).resolves.toEqual(receipt);
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/rehearsal/sessions/1/edits");
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual(edit);
  });

  it("maps a refused text to a permanent RehearsalError with the detail", async () => {
    vi.stubGlobal("fetch", reply(422, { detail: "Uma linha não pode começar com '## '." }));
    const error = await saveEdit(1, edit).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(RehearsalError);
    expect((error as RehearsalError).status).toBe(422);
    expect((error as RehearsalError).message).toBe("Uma linha não pode começar com '## '.");
    expect(isRetryableUpload(error)).toBe(false);
  });

  it("maps an unchanged text to a permanent RehearsalError", async () => {
    vi.stubGlobal("fetch", reply(409, { detail: "texto igual ao atual" }));
    const error = await saveEdit(1, edit).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(RehearsalError);
    expect((error as RehearsalError).message).toBe("texto igual ao atual");
    expect(isRetryableUpload(error)).toBe(false);
  });
});

describe("blockBreakingLine", () => {
  it("is a line starting with '## ' or a '---' line", () => {
    expect(blockBreakingLine("a\n## b")).toBe(true);
    expect(blockBreakingLine("a\n---\nb")).toBe(true);
    expect(blockBreakingLine("---")).toBe(true);
  });

  it("is not '## ' or dashes inside a line", () => {
    expect(blockBreakingLine("a ## b")).toBe(false);
    expect(blockBreakingLine("a--b")).toBe(false);
  });
});

describe("normalizeScriptText", () => {
  it("applies the server's body rules", () => {
    expect(normalizeScriptText('  "Olá.\n\n\n\nTchau."\n')).toBe("Olá.\n\nTchau.");
  });

  it("drops a trailing newline", () => {
    expect(normalizeScriptText("Usei um método simples.\n")).toBe("Usei um método simples.");
  });

  it("leaves a normalised text unchanged", () => {
    expect(normalizeScriptText("Bom dia a todos.\n\nVou começar agora.")).toBe(
      "Bom dia a todos.\n\nVou começar agora.",
    );
  });
});

describe("isSameText", () => {
  it("is the 409 for an unchanged text and nothing else", () => {
    expect(isSameText(409, "texto igual ao atual")).toBe(true);
    expect(isSameText(409, "Há um ensaio em andamento.")).toBe(false);
    expect(isSameText(422, "texto igual ao atual")).toBe(false);
  });
});

describe("saveScriptSlide", () => {
  it("PUTs the text to the slide's route", async () => {
    const calls: { url: string; init: RequestInit }[] = [];
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      calls.push({ url, init });
      return new Response(JSON.stringify({ edit_id: 3, slide_n: 2, text: "Novo.", word_count: 1 }), { status: 200 });
    });
    const receipt = await saveScriptSlide(2, "Novo.");
    expect(receipt.edit_id).toBe(3);
    expect(calls[0].url).toBe("/api/rehearsal/script/slides/2");
    expect(calls[0].init.method).toBe("PUT");
    expect(JSON.parse(calls[0].init.body as string)).toEqual({ text: "Novo." });
  });
});
