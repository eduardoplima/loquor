/** What differs between rehearsal instances, for the pure renderers and the view: language,
 * copy, pace target, routes and hashes. `PT_CONTEXT` is the defence rehearsal, the default
 * everywhere. Pure, no DOM. */

import { createRehearsalApi, EN_BACKEND, PT_API, type RehearsalApi } from "./rehearsalApi";
import { rehearsalHashes, type RehearsalHashes } from "./rehearsalHash";
import { EN, PT, type RehearsalStrings } from "./rehearsalStrings";

export interface RehearsalContext {
  /** The `lang` of the script's text (the editor's spellcheck language). */
  lang: string;
  text: RehearsalStrings;
  /** The words-per-minute target the report shows the pace against. */
  paceWpm: number;
  api: RehearsalApi;
  hashes: RehearsalHashes;
}

/** The scripts were written for this pace (the defence and the JURIX scripts alike). */
export const DEFAULT_PACE_WPM = 120;

export const PT_CONTEXT: RehearsalContext = {
  lang: "pt-BR",
  text: PT,
  paceWpm: DEFAULT_PACE_WPM,
  api: PT_API,
  hashes: rehearsalHashes("rehearsal"),
};

export const JURIX_REHEARSAL_PREFIX = "jurix-rehearsal";

/** The English run-through of one JURIX script. */
export function jurixRehearsalContext(slug: string): RehearsalContext {
  return {
    lang: "en",
    text: EN,
    paceWpm: DEFAULT_PACE_WPM,
    api: createRehearsalApi(`/api/jurix/rehearsal/${encodeURIComponent(slug)}`, EN_BACKEND),
    hashes: rehearsalHashes(JURIX_REHEARSAL_PREFIX, slug),
  };
}
