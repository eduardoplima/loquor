/**
 * The reveal.js deck served from `LOQUOR_REHEARSAL_DECK`, shared by the take and the review.
 * `scrollActivationWidth=0` keeps reveal 5.2 out of its scroll view, which it enters on its own
 * below 435px; there `slide()` only scrolls and the thumbnails drifted one slide off from S19.
 */
export const DECK_URL = "/rehearsal-deck/index.html?hash=false&scrollActivationWidth=0";

/** Whether the server has a deck configured; any error counts as no. */
export async function deckAvailable(): Promise<boolean> {
  try {
    return (await fetch(DECK_URL, { method: "HEAD" })).ok;
  } catch {
    return false;
  }
}

/** Moves the deck in this iframe to slide `n` (1-based); a no-op until it has a window. */
export function showDeckSlide(iframe: HTMLIFrameElement, n: number): void {
  iframe.contentWindow?.postMessage(JSON.stringify({ method: "slide", args: [n - 1, 0] }), "*");
}
