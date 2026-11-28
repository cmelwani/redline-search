// Per-browser memory: which version of each contract this reviewer last
// opened. localStorage can throw (private windows, blocked storage), so every
// access is wrapped: worst case we just forget.

const SEEN_PREFIX = 'redline.lastSeen.';

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // Storage unavailable: the queue will simply show everything as new.
  }
}

/** The last version of `docId` this browser opened, or 0 if never. */
export function getLastSeen(docId: string): number {
  const n = Number(read(SEEN_PREFIX + docId));
  return Number.isInteger(n) && n > 0 ? n : 0;
}

/**
 * Overwrite rather than keep the max: the API's store is in memory, so after
 * a server restart versions start again at 1 and an old, higher number would
 * hide real changes.
 */
export function markSeen(docId: string, version: number): void {
  write(SEEN_PREFIX + docId, String(version));
}
