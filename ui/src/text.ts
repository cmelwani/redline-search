// Code point helpers.
//
// The API counts positions in Unicode code points (Python str indexing).
// JavaScript strings index by UTF-16 units, so "😀" has length 2 in JS but 1
// in the API. Array.from(str) splits a string into code points, so every
// position we send or receive goes through these helpers.
import type { AppliedChange } from './types';

export const codePoints = (s: string): string[] => Array.from(s);

export const cpLength = (s: string): number => Array.from(s).length;

export function cpSlice(s: string, start: number, end: number): string {
  return Array.from(s).slice(start, end).join('');
}

/** A UTF-16 offset into `s` (what the DOM gives us) as a code point offset. */
export function utf16ToCp(s: string, utf16Offset: number): number {
  return Array.from(s.slice(0, utf16Offset)).length;
}

/** Same rule as the server: first non-empty line, trimmed. */
export function titleOf(text: string): string {
  const line = text.split(/\r?\n/).find((l) => l.trim() !== '');
  return line ? line.trim() : 'Untitled';
}

// ---------- Redline segments ----------

export interface Range {
  start: number;
  end: number;
}

/**
 * A piece of the rendered contract. "text" and "ins" are current text and
 * know where they start (in code points), so a browser selection inside them
 * can be turned back into API positions. "del" is old text shown for review
 * only: it is not in the current version, so it has no position.
 */
export type Segment =
  | { kind: 'text'; start: number; text: string; flash: boolean }
  | { kind: 'ins'; start: number; text: string; change: number; flash: boolean }
  | { kind: 'del'; text: string; change: number };

/**
 * Split the current text into segments: unchanged text, and for each change
 * of the latest batch its deleted old text followed by its inserted new text.
 * `flash` (e.g. a search hit) is split out so it can be highlighted.
 */
export function buildSegments(
  text: string,
  changes: AppliedChange[],
  flash: Range | null = null,
): Segment[] {
  const chars = codePoints(text);
  const out: Segment[] = [];

  const pushCurrent = (kind: 'text' | 'ins', from: number, to: number, change = -1) => {
    if (from >= to) return;
    const cuts = [from, to];
    if (flash) cuts.push(flash.start, flash.end);
    const points = [...new Set(cuts.filter((p) => p >= from && p <= to))].sort((a, b) => a - b);
    for (let i = 0; i + 1 < points.length; i++) {
      const [a, b] = [points[i], points[i + 1]];
      const piece = chars.slice(a, b).join('');
      const isFlash = flash !== null && a >= flash.start && b <= flash.end;
      out.push(
        kind === 'ins'
          ? { kind, start: a, text: piece, change, flash: isFlash }
          : { kind, start: a, text: piece, flash: isFlash },
      );
    }
  };

  let pos = 0;
  for (const c of [...changes].sort((a, b) => a.newStart - b.newStart)) {
    pushCurrent('text', pos, c.newStart);
    if (c.oldText) out.push({ kind: 'del', text: c.oldText, change: c.index });
    pushCurrent('ins', c.newStart, c.newEnd, c.index);
    pos = Math.max(pos, c.newEnd);
  }
  pushCurrent('text', pos, chars.length);
  return out;
}
