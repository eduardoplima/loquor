/** The take's audio in the report: one <audio> that plays every recorded segment in order,
 * so the whole take is heard as delivered, with a label naming the slide being heard.
 * Copy comes from the instance's `RehearsalContext` (Portuguese by default), never i18n.ts. */

import type { RehearsalReport } from "./rehearsalApi";
import { PT_CONTEXT, type RehearsalContext } from "./rehearsalContext";

export interface PlaylistItem {
  segment_id: number;
  slide_n: number;
  title: string;
  part: number;
  duration_ms: number;
  offset_ms: number;
  url: string;
}

/** Every segment of every slide, in report order, whatever its analysis status: a failed
 * analysis still has its audio. */
export function buildPlaylist(report: RehearsalReport, ctx: RehearsalContext = PT_CONTEXT): PlaylistItem[] {
  const items: PlaylistItem[] = [];
  let offset = 0;
  for (const slide of report.slides) {
    for (const seg of slide.segments) {
      items.push({
        segment_id: seg.id,
        slide_n: slide.metrics.n,
        title: slide.title,
        part: seg.part,
        duration_ms: seg.duration_ms,
        offset_ms: offset,
        url: ctx.api.segmentAudioUrl(report.session_id, seg.id),
      });
      offset += seg.duration_ms;
    }
  }
  return items;
}

export function firstIndexOfSlide(playlist: PlaylistItem[], slide_n: number): number {
  return playlist.findIndex((item) => item.slide_n === slide_n);
}

/** m:ss, rounded as the report's clocks are (`formatClock`, not imported: it imports us). */
function clock(ms: number): string {
  const s = Math.round(Math.max(0, ms) / 1000);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function playerLabel(
  playlist: PlaylistItem[],
  index: number,
  positionMs: number,
  ctx: RehearsalContext = PT_CONTEXT,
): string {
  const t = ctx.text;
  const item = playlist[index];
  if (!item) return t.noAudio;
  const parts = playlist.filter((i) => i.slide_n === item.slide_n).length;
  const part = parts > 1 ? t.part(item.part) : "";
  const last = playlist[playlist.length - 1];
  const total = last.offset_ms + last.duration_ms;
  return t.playing(item.slide_n, item.title, part, clock(item.offset_ms + positionMs), clock(total));
}

export function playerHtml(ctx: RehearsalContext = PT_CONTEXT): string {
  const t = ctx.text;
  return `<div class="rehearsal-player"><button type="button" class="rehearsal-play" aria-label="${t.playLabel}">${t.play}</button><span class="rehearsal-player-label" role="status"></span><audio class="rehearsal-audio" controls preload="none"></audio></div>`;
}

export interface PlayerHandle {
  playSlide(slide_n: number): void;
  dispose(): void;
}

/** Wires a `playerHtml()` node. The audio's src is set only when an item is played. */
export function attachPlayer(
  root: HTMLElement,
  playlist: PlaylistItem[],
  ctx: RehearsalContext = PT_CONTEXT,
): PlayerHandle {
  const t = ctx.text;
  const button = root.querySelector<HTMLButtonElement>(".rehearsal-play")!;
  const label = root.querySelector<HTMLElement>(".rehearsal-player-label")!;
  const audio = root.querySelector<HTMLAudioElement>(".rehearsal-audio")!;
  let index = 0;
  let disposed = false;
  /** Load failures skipped over, kept in front of the label until the item played after
   * them ends or the listener jumps elsewhere. */
  let failures: string[] = [];
  /** The playlist ran out (ended, or the last item failed): the next press starts over. */
  let finished = false;

  const showLabel = (text: string) => {
    label.textContent = [...failures, text].filter(Boolean).join(" ");
  };

  if (!playlist.length) {
    button.disabled = true;
    label.textContent = playerLabel(playlist, 0, 0, ctx);
  }

  const showButton = () => {
    const playing = !audio.paused;
    button.textContent = playing ? `⏸ ${t.pause}` : t.play;
    button.setAttribute("aria-label", playing ? t.pause : t.playLabel);
  };

  /** Plays the current item; loads it first when the audio holds another one. */
  const play = () => {
    const item = playlist[index];
    if (!item || disposed) return;
    if (audio.getAttribute("src") !== item.url) audio.src = item.url;
    showLabel(playerLabel(playlist, index, audio.currentTime * 1000, ctx));
    audio.play().catch(() => {
      // A load failure arrives as an `error` event; a refused play leaves the player paused.
    });
  };

  /** The next item, or back to the start after the last. */
  const advance = () => {
    if (index + 1 < playlist.length) {
      index += 1;
      play();
      return false;
    }
    index = 0;
    finished = true;
    return true;
  };

  button.addEventListener("click", () => {
    if (audio.paused) {
      if (finished) failures = []; // a restart leaves the last run's notice behind
      finished = false;
      play();
    } else audio.pause();
  });
  audio.addEventListener("play", showButton);
  audio.addEventListener("pause", showButton);
  audio.addEventListener("timeupdate", () => {
    if (playlist[index] && audio.getAttribute("src") === playlist[index].url)
      showLabel(playerLabel(playlist, index, audio.currentTime * 1000, ctx));
  });
  audio.addEventListener("ended", () => {
    failures = [];
    if (advance()) showLabel("");
    showButton();
  });
  audio.addEventListener("error", () => {
    if (disposed || !playlist[index]) return;
    failures.push(t.audioFailed(playlist[index].slide_n));
    if (advance()) showLabel(""); // the last item: the notice alone
    showButton();
  });

  return {
    playSlide(slide_n) {
      const i = firstIndexOfSlide(playlist, slide_n);
      if (i < 0) return;
      failures = [];
      finished = false;
      index = i;
      if (audio.getAttribute("src") === playlist[i].url) audio.currentTime = 0;
      play();
    },
    dispose() {
      disposed = true;
      audio.pause();
    },
  };
}
