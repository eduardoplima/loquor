/** Shared controller for reference, personal clips, and recording playback. */
let active: HTMLAudioElement | null = null;
let resetActive: (() => void) | null = null;

export function stopPlayback(): void {
  active?.pause();
  resetActive?.();
  active = null;
  resetActive = null;
}

export function playAudio(audio: HTMLAudioElement, reset = () => {}, error = () => {}): void {
  stopPlayback();
  document.querySelectorAll("audio").forEach((element) => element.pause());
  active = audio;
  resetActive = reset;
  const finish = () => {
    if (active !== audio) return;
    stopPlayback();
  };
  const fail = () => {
    if (active !== audio) return;
    finish();
    error();
  };
  audio.onended = finish;
  audio.onerror = fail;
  void audio.play().catch(fail);
}

export type SequenceResult = "finished" | "interrupted" | "failed";

/** Play several clips back to back through the shared controller, on one element so the
 * browser's autoplay unlock carries from line to line. `playAudio` runs its reset for a
 * natural end and for an interruption alike; the element's own `ended` flag tells them
 * apart. The next clip starts a microtask later, once `stopPlayback` has finished clearing
 * the controller, because starting it from inside the reset would re-enter it. */
export function playSequence(
  urls: string[],
  handlers: { onSegment: (index: number) => void; onDone: (result: SequenceResult) => void },
): void {
  if (urls.length === 0) {
    handlers.onDone("finished");
    return;
  }
  const audio = new Audio();
  let failed = false;
  const play = (index: number) => {
    audio.src = urls[index];
    handlers.onSegment(index);
    playAudio(
      audio,
      () =>
        queueMicrotask(() => {
          if (failed) handlers.onDone("failed");
          else if (!audio.ended) handlers.onDone("interrupted");
          else if (index + 1 < urls.length) play(index + 1);
          else handlers.onDone("finished");
        }),
      () => {
        failed = true;
      },
    );
  };
  play(0);
}

export function bindWordPlayback(container: HTMLElement, french: boolean, referenceLanguage = french ? "fr" : "en"): void {
  const status = container.querySelector<HTMLElement>(".word-playback-status")!;
  for (const button of container.querySelectorAll<HTMLButtonElement>("[data-pronounce-word], [data-word-clip]")) {
    const label = button.textContent;
    button.addEventListener("click", () => {
      if (button.disabled) return;
      if (button.getAttribute("aria-pressed") === "true") {
        stopPlayback();
        return;
      }
      const params = new URLSearchParams({
        word: button.dataset.pronounceWord ?? "", language: referenceLanguage,
      });
      const audio = new Audio(button.dataset.wordClip ?? `/api/pronunciation/reference?${params}`);
      status.textContent = "";
      playAudio(audio, () => {
        button.setAttribute("aria-pressed", "false");
        button.textContent = label;
      }, () => {
        status.textContent = french ? "Lecture impossible. Réessayez." : "Playback unavailable. Try again.";
      });
      button.setAttribute("aria-pressed", "true");
      button.textContent = french ? "Arrêter" : "Stop";
    });
  }
}
