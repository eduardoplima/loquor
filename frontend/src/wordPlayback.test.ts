import { afterEach, expect, it, vi } from "vitest";
import { bindWordPlayback, playAudio, stopPlayback } from "./wordPlayback";

afterEach(() => { stopPlayback(); vi.unstubAllGlobals(); });

it("shares playback across model, personal clips and full recordings", async () => {
  const audios: { src: string; pause: ReturnType<typeof vi.fn>; onended?: () => void; onerror?: () => void }[] = [];
  vi.stubGlobal("Audio", class {
    pause = vi.fn();
    play = vi.fn().mockResolvedValue(undefined);
    addEventListener = vi.fn();
    constructor(public src: string) { audios.push(this); }
  });
  vi.stubGlobal("document", { querySelectorAll: () => [] });
  const makeButton = (word: string) => {
    const attributes = new Map([["aria-pressed", "false"]]);
    let click = () => {};
    return {
      dataset: word.startsWith("/") ? { wordClip: word } : { pronounceWord: word }, textContent: "Écouter",
      getAttribute: (name: string) => attributes.get(name),
      setAttribute: (name: string, value: string) => attributes.set(name, value),
      addEventListener: (_: string, callback: () => void) => { click = callback; },
      click: () => click(),
    };
  };
  const buttons = [makeButton("m’entendez"), makeButton("/api/recordings/7/audio/clip?start_ms=100&end_ms=600")];
  const status = { textContent: "" };
  const container = {
    querySelector: () => status, querySelectorAll: () => buttons,
  } as unknown as HTMLElement;
  bindWordPlayback(container, true);
  buttons[0].click();
  const url = new URL(audios[0].src, "http://localhost");
  expect(url.searchParams.get("word")).toBe("m’entendez");
  expect(url.searchParams.get("language")).toBe("fr");
  buttons[1].click();
  expect(audios[1].src).toBe("/api/recordings/7/audio/clip?start_ms=100&end_ms=600");
  expect(audios[0].pause).toHaveBeenCalled();
  expect(buttons[0].getAttribute("aria-pressed")).toBe("false");
  buttons[1].click();
  expect(audios).toHaveLength(2);
  expect(audios[1].pause).toHaveBeenCalled();
  buttons[0].click();
  audios[2].onended?.();
  expect(buttons[0].textContent).toBe("Écouter");
  buttons[1].click();
  audios[3].onerror?.();
  expect(status.textContent).toContain("Lecture impossible");
  expect(buttons[1].getAttribute("aria-pressed")).toBe("false");
  buttons[0].click();
  const full = new Audio("/api/recordings/7/audio");
  playAudio(full);
  expect(audios[4].pause).toHaveBeenCalled();
  expect(buttons[0].getAttribute("aria-pressed")).toBe("false");
  buttons[1].click();
  expect(audios[5].pause).toHaveBeenCalled();
  const reset = vi.fn();
  const error = vi.fn();
  const broken = new Audio("broken");
  vi.mocked(broken.play).mockRejectedValueOnce(new Error("unavailable"));
  playAudio(broken, reset, error);
  await Promise.resolve();
  expect(reset).toHaveBeenCalledOnce();
  expect(error).toHaveBeenCalledOnce();
  const englishButton = makeButton("bonjour");
  bindWordPlayback({
    querySelector: () => status, querySelectorAll: () => [englishButton],
  } as unknown as HTMLElement, false, "fr");
  englishButton.click();
  expect(englishButton.textContent).toBe("Stop");
  expect(new URL(audios.at(-1)!.src, "http://localhost").searchParams.get("language")).toBe("fr");
});
