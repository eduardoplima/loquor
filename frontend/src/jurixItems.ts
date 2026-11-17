/** Pure helpers for the JURIX drills: grouping, progress, ordering, weak-word filtering.
 * No DOM. */

import type { ItemKind, JurixItem, WeakWord } from "./jurixApi";
import { JURIX_REHEARSAL_PREFIX } from "./rehearsalContext";
import { parseRehearsalHash, type RehearsalTarget } from "./rehearsalHash";

export interface Group {
  key: string;
  title: string;
  items: JurixItem[];
}

export interface Progress {
  done: number;
  total: number;
  /** Mean of the best scores of the attempted items that have one; null when none. */
  meanBest: number | null;
}

export type ListSpec =
  | { kind: "term" }
  | { kind: "number" }
  | { kind: "sentence"; source: string };

export const WEAK_WORD_LIMIT = 20;
export const WEAK_WORD_MIN_N = 2;

/** Function words that dominate any lowest-scoring list and teach nothing. */
export const STOP_WORDS: ReadonlySet<string> = new Set(
  (
    "a an and are as at be been but by can could did do does for from had has have he her his i " +
    "if in into is it its me my no not of on or our she so than that the their them then there " +
    "these they this those to up us was we were what when which who will with would you your"
  ).split(" "),
);

export function itemsOf(items: readonly JurixItem[], spec: ListSpec): JurixItem[] {
  return items.filter(
    (i) => i.kind === spec.kind && (spec.kind !== "sentence" || i.source === spec.source),
  );
}

/** Groups in order of first appearance. */
function groupBy(items: readonly JurixItem[], keyOf: (i: JurixItem) => [string, string]): Group[] {
  const groups = new Map<string, Group>();
  for (const item of items) {
    const [key, title] = keyOf(item);
    let group = groups.get(key);
    if (!group) groups.set(key, (group = { key, title, items: [] }));
    group.items.push(item);
  }
  return [...groups.values()];
}

/** Terms grouped by category. */
export function groupByCategory(items: readonly JurixItem[]): Group[] {
  return groupBy(items, (i) => [i.category ?? "", i.category ?? "Other"]);
}

/** Sentences (or numbers) grouped by script block, ordered by block number. */
export function groupByBlock(items: readonly JurixItem[]): Group[] {
  const groups = groupBy(items, (i) => [
    String(i.block_n ?? ""),
    i.block_n == null ? "Other" : `S${i.block_n}${i.block_title ? ` — ${i.block_title}` : ""}`,
  ]);
  return groups.sort((a, b) => blockNumber(a) - blockNumber(b));
}

function blockNumber(group: Group): number {
  return group.items[0].block_n ?? Number.MAX_SAFE_INTEGER;
}

export function groupsFor(items: readonly JurixItem[], spec: ListSpec): Group[] {
  const own = itemsOf(items, spec);
  return spec.kind === "term" ? groupByCategory(own) : groupByBlock(own);
}

export function progress(items: readonly JurixItem[]): Progress {
  const done = items.filter((i) => i.attempts > 0).length;
  const best = items.map((i) => i.best_score).filter((s): s is number => s !== null);
  const meanBest = best.length ? best.reduce((a, b) => a + b, 0) / best.length : null;
  return { done, total: items.length, meanBest };
}

/** The item to drill next: never attempted first (list order), then the lowest best score
 * (an attempted item with no score counts as the weakest). `afterId` excludes the item just
 * drilled unless it is the only one. Null for an empty list. */
export function nextWeakest(items: readonly JurixItem[], afterId?: string): JurixItem | null {
  const pool = items.filter((i) => i.id !== afterId);
  const candidates = pool.length ? pool : [...items];
  let best: JurixItem | null = null;
  const rank = (i: JurixItem): number =>
    i.attempts === 0 ? -2 : i.best_score === null ? -1 : i.best_score;
  for (const item of candidates) if (best === null || rank(item) < rank(best)) best = item;
  return best;
}

/** Content words only, seen at least twice, weakest first, at most 20. */
export function filterWeakWords(words: readonly WeakWord[]): WeakWord[] {
  return words
    .filter((w) => w.n >= WEAK_WORD_MIN_N && !STOP_WORDS.has(w.word.toLowerCase()))
    .sort((a, b) => a.mean_score - b.mean_score || a.word.localeCompare(b.word))
    .slice(0, WEAK_WORD_LIMIT);
}

/** The item a weak word links to: the first of its items, a term preferred. */
export function itemForWord(word: WeakWord, items: readonly JurixItem[]): JurixItem | null {
  const byId = new Map(items.map((i) => [i.id, i]));
  const found = word.item_ids.map((id) => byId.get(id)).filter((i): i is JurixItem => !!i);
  return found.find((i) => i.kind === "term") ?? found[0] ?? null;
}

export function listHash(spec: ListSpec): string {
  return spec.kind === "term"
    ? "#jurix-terms"
    : spec.kind === "number"
      ? "#jurix-numbers"
      : `#jurix-sentences=${spec.source}`;
}

export function specOf(item: Pick<JurixItem, "kind" | "source">): ListSpec {
  return item.kind === "sentence" ? { kind: "sentence", source: item.source } : { kind: item.kind };
}

export const KIND_LABEL: Record<ItemKind, string> = {
  term: "Terms",
  number: "Numbers",
  sentence: "Sentences",
};

export type JurixTarget =
  | { view: "overview" }
  | { view: "list"; spec: ListSpec }
  /** A script's timed run-through: the take (no target), a report, or the script review. */
  | { view: "rehearsal"; slug: string; target?: RehearsalTarget };

/** The JURIX view a location hash names, or null when it is not a JURIX hash. The timed
 * rehearsal's hashes are `#jurix-rehearsal=<slug>`, `#jurix-rehearsal-script=<slug>` and
 * `#jurix-rehearsal-report=<slug>:<session id>` (`rehearsalHashes`). */
export function parseJurixHash(hash: string): JurixTarget | null {
  if (hash === "#jurix") return { view: "overview" };
  if (hash === "#jurix-terms") return { view: "list", spec: { kind: "term" } };
  if (hash === "#jurix-numbers") return { view: "list", spec: { kind: "number" } };
  const sentences = hash.match(/^#jurix-sentences=([\w.+-]+)$/);
  if (sentences) return { view: "list", spec: { kind: "sentence", source: sentences[1] } };
  const rehearsal = parseRehearsalHash(hash, JURIX_REHEARSAL_PREFIX, true);
  if (rehearsal?.key === undefined) return null;
  return rehearsal.target === undefined
    ? { view: "rehearsal", slug: rehearsal.key }
    : { view: "rehearsal", slug: rehearsal.key, target: rehearsal.target };
}

/** Why a script's timed rehearsal cannot be used, from its routes' refusal, in place of the
 * view: 404 (JURIX unconfigured, or no run-through for this slug) or 409 (content lint
 * errors). Null for any other failure, which the rehearsal's own status line reports. */
export function rehearsalUnavailableMessage(status: number, detail: string): string | null {
  if (status === 409)
    return "The timed rehearsal needs lint-clean content. Fix the errors listed on the JURIX overview, reload the content, then come back.";
  if (status !== 404) return null;
  if (detail.includes("LOQUOR_JURIX_DIR"))
    return "JURIX content is not configured. Set LOQUOR_JURIX_DIR to the directory with the scripts, then restart Loquor.";
  return `There is no timed rehearsal for this script (${detail}).`;
}

/** A script's run-through length: the sum of its blocks' targets, null if any is missing. */
export function scriptTargetSeconds(blocks: readonly { target_s: number | null }[]): number | null {
  let total = 0;
  for (const b of blocks) {
    if (b.target_s === null) return null;
    total += b.target_s;
  }
  return total;
}
