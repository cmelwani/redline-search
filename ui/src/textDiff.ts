// Turn a free-form edit of the whole contract into a batch of RANGE changes.
//
// The lawyer edits the full text in a textarea; the API wants a list of
// { start, end, replacement } on the version they started from. We diff the
// two texts word by word (jsdiff's diffWordsWithSpace keeps whitespace as its
// own tokens, so spacing and line-break edits are not lost) and walk the parts
// with a cursor into the ORIGINAL text:
//
//   unchanged part        -> move the cursor past it
//   run of removed/added  -> ONE change: start..end covers the removed text
//                            (empty for a pure insertion), replacement is the
//                            added text (empty for a pure deletion)
//
// Only removed and unchanged parts exist in the original, so only they move
// the cursor. Positions are Unicode code points, like every position in the
// API (Array.from counts code points; JS string length counts UTF-16 units).
//
// Every run is separated by a non-empty unchanged part, so the changes never
// overlap or touch, and applying them all to the original reproduces the
// edited text exactly.
import { diffWordsWithSpace } from 'diff';
import { codePoints, cpLength } from './text';

export interface RangeChange {
  start: number; // code points, in the original text
  end: number;
  replacement: string;
}

export function diffToRangeChanges(original: string, edited: string): RangeChange[] {
  const changes: RangeChange[] = [];
  let cursor = 0; // position in the original text
  let run: RangeChange | null = null; // the change being built

  for (const part of diffWordsWithSpace(original, edited)) {
    const length = cpLength(part.value);
    if (!part.added && !part.removed) {
      if (run) changes.push(run);
      run = null;
      cursor += length;
      continue;
    }
    run ??= { start: cursor, end: cursor, replacement: '' };
    if (part.removed) {
      run.end += length;
      cursor += length;
    } else {
      run.replacement += part.value;
    }
  }
  if (run) changes.push(run);
  return changes;
}

// ---------- Textarea line breaks ----------

/** A textarea's value always uses "\n" line breaks, whatever text it was given. */
export function toTextareaText(s: string): string {
  return s.replace(/\r\n?/g, '\n');
}

/**
 * diffToRangeChanges for text edited in a textarea. The textarea turned any
 * "\r\n" (or lone "\r") in `original` into "\n", so diff against that
 * normalized text, then map positions back to `original`, where "\r\n" is two
 * code points. Without this, every Windows line break would look deleted.
 */
export function textareaEditToRangeChanges(original: string, edited: string): RangeChange[] {
  const normalized = toTextareaText(original);
  const changes = diffToRangeChanges(normalized, edited);
  if (normalized === original) return changes;

  // toOriginal[i] = position in `original` of code point i of `normalized`.
  const chars = codePoints(original);
  const toOriginal: number[] = [];
  for (let i = 0; i < chars.length; i++) {
    toOriginal.push(i);
    if (chars[i] === '\r' && chars[i + 1] === '\n') i++; // one "\n" stands for both
  }
  toOriginal.push(chars.length);
  return changes.map((c) => ({ ...c, start: toOriginal[c.start], end: toOriginal[c.end] }));
}
