// What the suggesting surface draws: the reviewer's draft (segments, see
// suggestModel.ts) with the PENDING suggestions laid over it.
//
// Draft segments carry display offsets (data-off) so a DOM selection maps
// back to the model. A pending suggestion is a range of the base text plus a
// replacement: the base text inside its range is marked as struck by it, and
// its replacement is added right after its range as a separate piece. That
// piece is not base text and not part of the draft, so it has no display
// offset of its own: only `at`, the display offset it sits at (for the
// caret). Pending suggestions never overlap (the server refuses that).
import type { Seg } from './suggestModel';
import type { Range } from './text';
import type { AuthorType } from './types';

export interface PendingMark {
  id: string;
  start: number; // code points in the base text
  end: number;
  replacement: string;
  authorType: AuthorType;
}

export type Piece =
  | {
      kind: 'keep' | 'del' | 'ins'; // draft text
      text: string;
      off: number; // display offset (UTF-16)
      group?: number; // the draft suggestion it belongs to
      sug?: string; // base text struck by this pending suggestion
      author?: AuthorType; // ... and who made it
      flash?: boolean;
    }
  | { kind: 'pending'; text: string; at: number; sug: string; author: AuthorType };

export function layoutSurface(
  segs: Seg[],
  groupOf: (number | undefined)[],
  pending: PendingMark[],
  flash: Range | null = null,
): Piece[] {
  const sorted = [...pending].sort((a, b) => a.start - b.start || a.end - b.end);
  const out: Piece[] = [];
  let next = 0; // the next pending suggestion whose insertion is not drawn yet
  let off = 0; // display offset
  let base = 0; // base position, code points

  // Draw the insertion of every pending suggestion that ends at or before `pos`.
  const flush = (pos: number) => {
    while (next < sorted.length && sorted[next].end <= pos) {
      const s = sorted[next++];
      if (s.replacement) out.push({ kind: 'pending', text: s.replacement, at: off, sug: s.id, author: s.authorType });
    }
  };

  flush(0);
  segs.forEach((seg, k) => {
    const group = groupOf[k];
    if (seg.kind === 'ins') {
      out.push({ kind: 'ins', text: seg.text, off, group });
      off += seg.text.length;
      return;
    }
    const chars = Array.from(seg.text);
    const end = base + chars.length;
    const cuts = new Set([base, end]);
    for (const r of [...sorted, ...(flash ? [flash] : [])]) {
      if (r.start > base && r.start < end) cuts.add(r.start);
      if (r.end > base && r.end < end) cuts.add(r.end);
    }
    const points = [...cuts].sort((a, b) => a - b);
    for (let i = 0; i + 1 < points.length; i++) {
      const [x, y] = [points[i], points[i + 1]];
      const text = chars.slice(x - base, y - base).join('');
      const owner = sorted.find((s) => s.start < s.end && s.start <= x && y <= s.end);
      out.push({
        kind: seg.kind,
        text,
        off,
        group,
        sug: owner?.id,
        author: owner?.authorType,
        flash: flash !== null && flash.start <= x && y <= flash.end,
      });
      off += text.length;
      flush(y);
    }
    base = end;
  });
  flush(Infinity);
  return out;
}
