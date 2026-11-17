/** The location hashes of a rehearsal instance, built from a prefix and an optional key (the
 * JURIX script slug), and their parser. Pure.
 *
 * Unkeyed (the defence rehearsal, prefix `rehearsal`): `#rehearsal`, `#rehearsal-script`,
 * `#rehearsal-report=7`. Keyed (prefix `jurix-rehearsal`, key `talk`):
 * `#jurix-rehearsal=talk`, `#jurix-rehearsal-script=talk`, `#jurix-rehearsal-report=talk:7`. */

export interface RehearsalHashes {
  home: string;
  script: string;
  report(sessionId: number): string;
}

/** What `show()` takes: nothing for the take, a session id for its report, "script" for the
 * script review. */
export type RehearsalTarget = number | "script" | undefined;

export function rehearsalHashes(prefix: string, key?: string): RehearsalHashes {
  const keyed = key === undefined ? "" : `=${key}`;
  return {
    home: `#${prefix}${keyed}`,
    script: `#${prefix}-script${keyed}`,
    report: (id) => `#${prefix}-report=${key === undefined ? "" : `${key}:`}${id}`,
  };
}

const KEY = "[\\w.+-]+";
const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** The instance and view a hash names under `prefix`, or null. `keyed` says whether the
 * prefix carries a key (`=slug`); the unkeyed result has `key: undefined`. */
export function parseRehearsalHash(
  hash: string,
  prefix: string,
  keyed: boolean,
): { key: string | undefined; target: RehearsalTarget } | null {
  const p = escape(prefix);
  const k = keyed ? `=(${KEY})` : "()";
  let m = hash.match(new RegExp(`^#${p}${k}$`));
  if (m) return { key: m[1] || undefined, target: undefined };
  m = hash.match(new RegExp(`^#${p}-script${k}$`));
  if (m) return { key: m[1] || undefined, target: "script" };
  m = hash.match(new RegExp(`^#${p}-report=${keyed ? `(${KEY}):` : "()"}(\\d+)$`));
  if (m) return { key: m[1] || undefined, target: Number(m[2]) };
  return null;
}
