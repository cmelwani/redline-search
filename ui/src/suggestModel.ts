// Suggest mode: a tracked-changes draft, as a list of segments over the base text.
//
//   keep  base text left as it is
//   del   base text the reviewer struck out (still shown, struck through)
//   ins   text the reviewer added
//
// keep + del, in order, is always exactly the base text: deleting never removes
// base text, it only turns keep into del. keep + ins is the proposed text.
// Everything the editor shows is "display text": every segment, in order.
//
// Positions inside the model are UTF-16 offsets into the display text (what
// the DOM selection gives us). Positions sent to the API are code points in
// the BASE text (see groupSuggestions). Pure functions only: no DOM, no React.
import { cpLength } from './text';

export type SegKind = 'keep' | 'del' | 'ins';

export interface Seg {
  kind: SegKind;
  text: string;
}

/** The result of an edit: the new segments and where the caret goes (display offset). */
export interface EditResult {
  segs: Seg[];
  caret: number;
}

export function fromBase(text: string): Seg[] {
  return text ? [{ kind: 'keep', text }] : [];
}

/** Drop empty segments and merge neighbours of the same kind. */
export function normalize(segs: Seg[]): Seg[] {
  const out: Seg[] = [];
  for (const s of segs) {
    if (!s.text) continue;
    const last = out.at(-1);
    if (last && last.kind === s.kind) out[out.length - 1] = { kind: s.kind, text: last.text + s.text };
    else out.push({ kind: s.kind, text: s.text });
  }
  return out;
}

const join = (segs: Seg[], kinds: SegKind[]) =>
  segs
    .filter((s) => kinds.includes(s.kind))
    .map((s) => s.text)
    .join('');

export const toBaseText = (segs: Seg[]) => join(segs, ['keep', 'del']);
export const toProposedText = (segs: Seg[]) => join(segs, ['keep', 'ins']);
export const toDisplayText = (segs: Seg[]) => join(segs, ['keep', 'del', 'ins']);
export const displayLength = (segs: Seg[]) => segs.reduce((n, s) => n + s.text.length, 0);
export const hasChanges = (segs: Seg[]) => segs.some((s) => s.kind !== 'keep');

// ---------- Editing ----------

/**
 * Delete display range [from, to).
 *   keep -> del (base text stays visible, struck through)
 *   ins  -> removed for real (it was only ever the reviewer's own suggestion)
 *   del  -> unchanged (already struck: the caret just moves past it)
 * The caret lands at `from` for a backward delete (Backspace), and after the
 * struck text for a forward delete (Delete), so repeated presses keep going.
 */
export function applyDelete(
  segs: Seg[],
  from: number,
  to: number,
  direction: 'backward' | 'forward' = 'backward',
): EditResult {
  const out: Seg[] = [];
  let pos = 0;
  let stillShown = 0; // display units in [from, to) that remain visible (keep/del)
  for (const s of segs) {
    const start = pos;
    const end = pos + s.text.length;
    pos = end;
    if (end <= from || start >= to) {
      out.push(s);
      continue;
    }
    const a = Math.max(from, start) - start;
    const b = Math.min(to, end) - start;
    const mid = s.text.slice(a, b);
    out.push({ kind: s.kind, text: s.text.slice(0, a) });
    if (s.kind !== 'ins') {
      out.push({ kind: 'del', text: mid });
      stillShown += mid.length;
    }
    out.push({ kind: s.kind, text: s.text.slice(b) });
  }
  return { segs: normalize(out), caret: direction === 'backward' ? from : from + stillShown };
}

/**
 * Insert `text` at display offset `at`.
 *   inside or right after an insertion -> extends that insertion
 *   inside struck text, or right before it -> goes after the struck text
 *     (so a replacement reads "old struck, then new", like the redline)
 *   inside kept text -> splits it around a new insertion
 */
export function applyInsert(segs: Seg[], at: number, text: string): EditResult {
  if (!text) return { segs, caret: at };
  const out = segs.map((s) => ({ ...s }));
  const starts: number[] = [];
  let pos = 0;
  for (const s of out) {
    starts.push(pos);
    pos += s.text.length;
  }
  const total = pos;
  at = Math.max(0, Math.min(at, total));

  // Strictly inside a segment?
  const i = out.findIndex((s, k) => starts[k] < at && at < starts[k] + s.text.length);
  if (i !== -1) {
    const s = out[i];
    const o = at - starts[i];
    if (s.kind === 'ins') {
      s.text = s.text.slice(0, o) + text + s.text.slice(o);
      return { segs: normalize(out), caret: at + text.length };
    }
    if (s.kind === 'keep') {
      out.splice(i, 1, { kind: 'keep', text: s.text.slice(0, o) }, { kind: 'ins', text }, {
        kind: 'keep',
        text: s.text.slice(o),
      });
      return { segs: normalize(out), caret: at + text.length };
    }
    at = starts[i] + s.text.length; // inside struck text: go to its end
  }

  // At a boundary: r is the segment starting at `at` (or out.length), r - 1 ends there.
  let r = out.findIndex((_, k) => starts[k] === at);
  if (r === -1) r = out.length;
  if (r > 0 && out[r - 1].kind === 'ins') {
    out[r - 1].text += text;
  } else {
    while (r < out.length && out[r].kind === 'del') {
      at += out[r].text.length; // right before struck text: go past it
      r++;
    }
    if (r < out.length && out[r].kind === 'ins') out[r].text = text + out[r].text;
    else if (r > 0 && out[r - 1].kind === 'ins') out[r - 1].text += text;
    else out.splice(r, 0, { kind: 'ins', text });
  }
  return { segs: normalize(out), caret: at + text.length };
}

/** Type over a selection: strike/remove it, then insert after what stays visible. */
export function replaceRange(segs: Seg[], from: number, to: number, text: string): EditResult {
  if (from === to) return applyInsert(segs, from, text);
  const deleted = applyDelete(segs, from, to, 'forward');
  return applyInsert(deleted.segs, deleted.caret, text);
}

// ---------- Ranges for Backspace / Delete without a selection ----------

const WORD = /[\p{L}\p{N}]/u;
export const isWordChar = (ch: string) => WORD.test(ch);
export const hasWordChar = (s: string) => WORD.test(s);

const isLowSurrogate = (c: number) => c >= 0xdc00 && c <= 0xdfff;

/**
 * The display range one Backspace (backward) or Delete (forward) removes from
 * a collapsed caret: one code point, or one word plus the spaces before it.
 * Used when the browser does not give target ranges.
 */
export function deletionRange(
  display: string,
  caret: number,
  direction: 'backward' | 'forward',
  unit: 'char' | 'word' = 'char',
): { from: number; to: number } {
  if (direction === 'backward') {
    if (caret <= 0) return { from: 0, to: 0 };
    if (unit === 'char') {
      const step = caret >= 2 && isLowSurrogate(display.charCodeAt(caret - 1)) ? 2 : 1;
      return { from: caret - step, to: caret };
    }
    let i = caret;
    while (i > 0 && !isWordChar(display[i - 1])) i--;
    while (i > 0 && isWordChar(display[i - 1])) i--;
    return { from: i, to: caret };
  }
  if (caret >= display.length) return { from: caret, to: caret };
  if (unit === 'char') {
    const step = isLowSurrogate(display.charCodeAt(caret + 1)) ? 2 : 1;
    return { from: caret, to: caret + step };
  }
  let i = caret;
  while (i < display.length && !isWordChar(display[i])) i++;
  while (i < display.length && isWordChar(display[i])) i++;
  return { from: caret, to: i };
}

// ---------- Grouping into suggestions ----------

export type SuggestionKind = 'insert' | 'delete' | 'replace';

/** One suggestion as the API takes it, plus where it sits in the segments. */
export interface DraftSuggestion {
  start: number; // code points in the BASE text
  end: number;
  oldText: string; // base text over [start, end)
  replacement: string; // proposed text over the same span
  kind: SuggestionKind;
  firstSeg: number; // segments firstSeg..lastSeg make up this suggestion
  lastSeg: number;
}

/**
 * Walk the segments; consecutive del/ins segments are one suggestion. A keep
 * segment between two changes:
 *   contains a word character (letter or digit) -> the changes are separate
 *   only spaces / punctuation                    -> they merge into one, and
 *     the kept text becomes part of both its old text and its replacement
 * So "30" struck next to "45" inserted is one replacement, while changes in
 * two different words are two suggestions.
 */
export function groupSuggestions(segs: Seg[]): DraftSuggestion[] {
  const groups: DraftSuggestion[] = [];
  let cur: DraftSuggestion | null = null;
  let gap: { seg: Seg; index: number } | null = null; // punctuation-only keep after `cur`
  let base = 0; // code points of base text before the current segment
  let hasDel = false;
  let hasIns = false;

  const close = () => {
    if (cur) {
      // By what the reviewer did, not by the text: struck "shall" and "pay" with
      // the space between them kept is still a deletion.
      cur.kind = hasIns && hasDel ? 'replace' : hasDel ? 'delete' : 'insert';
      groups.push(cur);
    }
    cur = null;
    gap = null;
    hasDel = hasIns = false;
  };

  segs.forEach((s, index) => {
    const length = s.kind === 'ins' ? 0 : cpLength(s.text);
    if (s.kind === 'keep') {
      if (cur && !gap && !hasWordChar(s.text)) gap = { seg: s, index };
      else close();
    } else {
      if (!cur) {
        cur = { start: base, end: base, oldText: '', replacement: '', kind: 'insert', firstSeg: index, lastSeg: index };
      } else if (gap) {
        // A change follows the punctuation-only gap: merge across it.
        cur.oldText += gap.seg.text;
        cur.replacement += gap.seg.text;
        cur.end += cpLength(gap.seg.text);
        gap = null;
      }
      if (s.kind === 'del') {
        hasDel = true;
        cur.oldText += s.text;
        cur.end += length;
      } else {
        hasIns = true;
        cur.replacement += s.text;
      }
      cur.lastSeg = index;
    }
    base += length;
  });
  close();
  return groups;
}

/**
 * Take back one draft suggestion: its struck text becomes normal text again and
 * its inserted text disappears. Other suggestions are untouched. The caret goes
 * to where the suggestion started (a display offset).
 */
export function revertGroup(segs: Seg[], group: DraftSuggestion): EditResult {
  const caret = segs.slice(0, group.firstSeg).reduce((n, s) => n + s.text.length, 0);
  const reverted = segs.flatMap((s, i): Seg[] => {
    if (i < group.firstSeg || i > group.lastSeg) return [s];
    if (s.kind === 'ins') return [];
    return [{ kind: 'keep', text: s.text }];
  });
  return { segs: normalize(reverted), caret };
}

/** Apply suggestions (code point ranges, non-overlapping) to the base text. */
export function applySuggestions(base: string, suggestions: { start: number; end: number; replacement: string }[]): string {
  const chars = Array.from(base);
  let out = '';
  let last = 0;
  for (const s of [...suggestions].sort((a, b) => a.start - b.start)) {
    out += chars.slice(last, s.start).join('') + s.replacement;
    last = s.end;
  }
  return out + chars.slice(last).join('');
}

/** Display offset of a base code point position (for placing the caret at a search hit). */
export function baseToDisplay(segs: Seg[], baseCp: number): number {
  let display = 0;
  let remaining = baseCp;
  for (const s of segs) {
    if (s.kind === 'ins') {
      display += s.text.length;
      continue;
    }
    const chars = Array.from(s.text);
    if (remaining <= chars.length) {
      // Land before any insertion that follows, i.e. right at the base position.
      return display + chars.slice(0, remaining).join('').length;
    }
    remaining -= chars.length;
    display += s.text.length;
  }
  return display;
}

// ---------- Stable identity for notes ----------

export interface Identified {
  id: number;
  start: number;
  end: number;
}

/**
 * Give each new suggestion the id of the previous suggestion it grew out of,
 * so its note follows it while the reviewer keeps typing. Base positions
 * never move while drafting (the base text is fixed), so "grew out of" is
 * simply: their base ranges intersect (touching counts).
 *
 * Returns the ids and, for each new suggestion, every previous id it absorbed
 * (more than one when two suggestions merged), so their notes can be joined.
 */
export function carryIds(
  prev: Identified[],
  next: { start: number; end: number }[],
  nextId: number,
): { ids: number[]; absorbed: number[][]; nextId: number } {
  const claimed = new Set<number>();
  const matches = next.map((n) => prev.filter((p) => n.start <= p.end && p.start <= n.end).map((p) => p.id));
  const ids = matches.map((m) => {
    const id = m.find((x) => !claimed.has(x));
    if (id !== undefined) {
      claimed.add(id);
      return id;
    }
    return nextId++;
  });
  // A previous suggestion no new one claimed (it merged into a neighbour) gives its note to that neighbour.
  const given = new Set<number>();
  const absorbed = matches.map((m, i) => {
    const extra = m.filter((x) => x !== ids[i] && !claimed.has(x) && !given.has(x));
    extra.forEach((x) => given.add(x));
    return [ids[i], ...extra];
  });
  return { ids, absorbed, nextId };
}
