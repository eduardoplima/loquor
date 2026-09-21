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
