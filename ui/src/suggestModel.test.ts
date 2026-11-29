import { describe, expect, it } from 'vitest';
import {
  applyDelete,
  applyInsert,
  applySuggestions,
  baseToDisplay,
  carryIds,
  deletionRange,
  fromBase,
  groupSuggestions,
  normalize,
  replaceRange,
  revertGroup,
  toBaseText,
  toDisplayText,
  toProposedText,
  type Seg,
} from './suggestModel';

const keep = (text: string): Seg => ({ kind: 'keep', text });
const del = (text: string): Seg => ({ kind: 'del', text });
const ins = (text: string): Seg => ({ kind: 'ins', text });

/** Base text is never lost, and the grouped suggestions reproduce the proposed text. */
function checkInvariants(base: string, segs: Seg[]) {
  expect(toBaseText(segs)).toBe(base);
  expect(applySuggestions(base, groupSuggestions(segs))).toBe(toProposedText(segs));
  expect(normalize(segs)).toEqual(segs);
}

/** Type `text` at display offset `at` (selection [at, to) if given), like the editor does. */
function type(segs: Seg[], at: number, text: string, to = at) {
  return replaceRange(segs, at, to, text);
}

describe('normalize', () => {
  it('merges neighbours of the same kind and drops empty segments', () => {
    expect(normalize([keep('a'), keep('b'), ins(''), del('c'), del('d')])).toEqual([keep('ab'), del('cd')]);
  });
});

describe('applyInsert', () => {
  const base = 'pay in 30 days';

  it('splits kept text around a new insertion', () => {
    const r = applyInsert(fromBase(base), 6, ' full');
    expect(r.segs).toEqual([keep('pay in'), ins(' full'), keep(' 30 days')]);
    expect(r.caret).toBe(11);
    checkInvariants(base, r.segs);
  });

  it('extends an insertion when typing inside or right after it', () => {
    let r = applyInsert(fromBase(base), 3, ' X');
    r = applyInsert(r.segs, r.caret, 'Y'); // right after
    r = applyInsert(r.segs, 4, 'Z'); // inside
    expect(r.segs).toEqual([keep('pay'), ins(' ZXY'), keep(' in 30 days')]);
  });

  it('puts text typed inside struck text after it', () => {
    const struck = applyDelete(fromBase(base), 7, 9).segs; // "30"
    const r = applyInsert(struck, 8, '45'); // between "3" and "0"
    expect(r.segs).toEqual([keep('pay in '), del('30'), ins('45'), keep(' days')]);
    expect(r.caret).toBe(11);
    checkInvariants(base, r.segs);
  });

  it('puts text typed right before struck text after it', () => {
    const struck = applyDelete(fromBase(base), 7, 9).segs;
    const r = applyInsert(struck, 7, '45');
    expect(r.segs).toEqual([keep('pay in '), del('30'), ins('45'), keep(' days')]);
  });

  it('inserts at the very start and end, and into an empty document', () => {
    expect(applyInsert(fromBase('b'), 0, 'a').segs).toEqual([ins('a'), keep('b')]);
    expect(applyInsert(fromBase('a'), 1, 'b').segs).toEqual([keep('a'), ins('b')]);
    expect(applyInsert([], 0, 'x')).toEqual({ segs: [ins('x')], caret: 1 });
  });
});

describe('applyDelete', () => {
  const base = 'pay in 30 days';

  it('strikes base text instead of removing it', () => {
    const r = applyDelete(fromBase(base), 7, 10, 'backward'); // "30 "
    expect(r.segs).toEqual([keep('pay in '), del('30 '), keep('days')]);
    expect(r.caret).toBe(7);
    checkInvariants(base, r.segs);
  });

  it('removes the reviewer’s own insertion for real', () => {
    const typed = applyInsert(fromBase(base), 3, ' all').segs;
    const r = applyDelete(typed, 3, 7);
    expect(r.segs).toEqual([keep(base)]);
  });

  it('leaves struck text alone (Backspace just moves past it)', () => {
    const struck = applyDelete(fromBase(base), 7, 9).segs;
    const r = applyDelete(struck, 8, 9, 'backward');
    expect(r.segs).toEqual(struck);
    expect(r.caret).toBe(8);
  });

  it('puts the caret after struck text for a forward delete', () => {
    const r = applyDelete(fromBase(base), 7, 9, 'forward');
    expect(r.caret).toBe(9);
    const typed = applyInsert(fromBase(base), 7, 'XX').segs; // "pay in XX30 days"
    // Forward-deleting "XX3": the insertion disappears, "3" is struck: caret after "3".
    expect(applyDelete(typed, 7, 10, 'forward')).toEqual({
      segs: [keep('pay in '), del('3'), keep('0 days')],
      caret: 8,
    });
  });

  it('handles a range across keep, ins and del', () => {
    let segs = applyInsert(fromBase(base), 3, '!').segs; // pay! in 30 days
    segs = applyDelete(segs, 8, 10).segs; // strike "30"
    const r = applyDelete(segs, 2, 12); // "y! in 30 d"
    expect(r.segs).toEqual([keep('pa'), del('y in 30 d'), keep('ays')]);
    checkInvariants(base, r.segs);
  });
});

describe('replaceRange (typing over a selection)', () => {
  it('strikes the selection and inserts after it', () => {
    const r = type(fromBase('within 30 days'), 7, '45', 9);
    expect(r.segs).toEqual([keep('within '), del('30'), ins('45'), keep(' days')]);
    expect(r.caret).toBe(11);
  });
});

describe('deletionRange', () => {
  it('steps one code point, whole surrogate pairs included', () => {
    expect(deletionRange('ab', 2, 'backward')).toEqual({ from: 1, to: 2 });
    expect(deletionRange('a😀', 3, 'backward')).toEqual({ from: 1, to: 3 });
    expect(deletionRange('😀b', 0, 'forward')).toEqual({ from: 0, to: 2 });
    expect(deletionRange('ab', 0, 'backward')).toEqual({ from: 0, to: 0 });
  });

  it('steps one word plus the spaces next to it', () => {
    expect(deletionRange('pay in 30 days', 9, 'backward', 'word')).toEqual({ from: 7, to: 9 });
    expect(deletionRange('pay in 30 days', 10, 'backward', 'word')).toEqual({ from: 7, to: 10 });
    expect(deletionRange('pay in 30 days', 6, 'forward', 'word')).toEqual({ from: 6, to: 9 });
  });
});

describe('groupSuggestions', () => {
  const base = 'The Customer shall pay within 30 days under Delaware law.';
  const at = (needle: string) => base.indexOf(needle);

  it('a struck word next to its replacement is ONE replace suggestion', () => {
    const r = type(fromBase(base), at('30'), '45', at('30') + 2);
    const groups = groupSuggestions(r.segs);
    expect(groups).toHaveLength(1);
    expect(groups[0]).toMatchObject({ kind: 'replace', oldText: '30', replacement: '45', start: at('30'), end: at('30') + 2 });
    checkInvariants(base, r.segs);
  });

  it('changes in different sentences are separate suggestions', () => {
    let segs = type(fromBase(base), at('shall'), 'will', at('shall') + 5).segs;
    const d = baseToDisplay(segs, at('Delaware'));
    segs = type(segs, d, 'New York', d + 'Delaware'.length).segs;
    const groups = groupSuggestions(segs);
    expect(groups.map((g) => [g.oldText, g.replacement])).toEqual([
      ['shall', 'will'],
      ['Delaware', 'New York'],
    ]);
    checkInvariants(base, segs);
  });

  it('an unchanged WORD between two changes splits them', () => {
    // Strike "shall" and "within": "pay" sits between them.
    let segs = applyDelete(fromBase(base), at('shall'), at('shall') + 5).segs;
    segs = applyDelete(segs, at('within'), at('within') + 6).segs;
    const groups = groupSuggestions(segs);
    expect(groups.map((g) => g.kind)).toEqual(['delete', 'delete']);
    checkInvariants(base, segs);
  });

  it('only a space between two changes merges them, the space included', () => {
    // Strike "shall" and "pay": only " " between them.
    let segs = applyDelete(fromBase(base), at('shall'), at('shall') + 5).segs;
    segs = applyDelete(segs, at('pay'), at('pay') + 3).segs;
    const groups = groupSuggestions(segs);
    expect(groups).toHaveLength(1);
    expect(groups[0]).toMatchObject({ kind: 'delete', oldText: 'shall pay', replacement: ' ' });
    checkInvariants(base, segs);
  });

  it('merged keep text appears in order inside the replacement', () => {
    // "30 days" -> "45 business days": replace "30" and insert after the space.
    let segs = type(fromBase(base), at('30'), '45', at('30') + 2).segs;
    segs = applyInsert(segs, baseToDisplay(segs, at('days')), 'business ').segs;
    const groups = groupSuggestions(segs);
    expect(groups).toHaveLength(1);
    expect(groups[0]).toMatchObject({ kind: 'replace', oldText: '30 ', replacement: '45 business ' });
    checkInvariants(base, segs);
  });

  it('punctuation only between changes merges them too', () => {
    const segs = [keep('a'), del('b'), keep(', '), ins('c'), keep(' d')];
    expect(groupSuggestions(segs)).toEqual([
      { start: 1, end: 4, oldText: 'b, ', replacement: ', c', kind: 'replace', firstSeg: 1, lastSeg: 3 },
    ]);
  });

  it('a trailing punctuation-only keep is not part of the suggestion', () => {
    const segs = [keep('a '), ins('b'), keep('.')];
    expect(groupSuggestions(segs)).toEqual([
      { start: 2, end: 2, oldText: '', replacement: 'b', kind: 'insert', firstSeg: 1, lastSeg: 1 },
    ]);
  });

  it('counts base positions in code points', () => {
    const segs = [keep('😀 a'), del('b'), ins('c')];
    expect(groupSuggestions(segs)[0]).toMatchObject({ start: 3, end: 4 });
  });

  it('digits count as word characters, and non-Latin letters too', () => {
    expect(groupSuggestions([del('a'), keep(' 1 '), del('b')])).toHaveLength(2);
    expect(groupSuggestions([del('a'), keep(' é '), del('b')])).toHaveLength(2);
    expect(groupSuggestions([del('a'), keep(' — '), del('b')])).toHaveLength(1);
  });

  it('random edits always reproduce the proposed text', () => {
    let seed = 42;
    const rand = (n: number) => {
      seed = (seed * 1103515245 + 12345) % 2147483648;
      return seed % n;
    };
    const pieces = ['a', 'b', ' ', '.', '😀', '\n', 'xy', ', '];
    for (let round = 0; round < 300; round++) {
      const baseText = Array.from({ length: 1 + rand(30) }, () => pieces[rand(pieces.length)]).join('');
      let segs = fromBase(baseText);
      for (let step = 0; step < 12; step++) {
        const display = toDisplayText(segs);
        // Snap to code point boundaries, like a real caret.
        const snap = (i: number) => (i > 0 && i < display.length && /[\udc00-\udfff]/.test(display[i]) ? i - 1 : i);
        const a = snap(rand(display.length + 1));
        const b = snap(Math.min(display.length, a + rand(4)));
        segs = rand(2) ? replaceRange(segs, a, b, pieces[rand(pieces.length)]).segs : applyDelete(segs, a, b).segs;
        checkInvariants(baseText, segs);
      }
    }
  });
});

describe('baseToDisplay', () => {
  it('maps base code points past insertions to display offsets', () => {
    const segs = [keep('😀a'), ins('XY'), del('b'), keep('c')];
    expect(baseToDisplay(segs, 1)).toBe(2); // after the emoji (2 UTF-16 units)
    expect(baseToDisplay(segs, 3)).toBe(6); // before "c": past "XY" and struck "b"
  });
});

describe('carryIds', () => {
  it('keeps the id of the suggestion a new one grew out of', () => {
    const prev = [{ id: 1, start: 10, end: 12 }];
    expect(carryIds(prev, [{ start: 10, end: 14 }], 2)).toEqual({ ids: [1], absorbed: [[1]], nextId: 2 });
  });

  it('gives new suggestions fresh ids', () => {
    const prev = [{ id: 1, start: 10, end: 12 }];
    expect(carryIds(prev, [{ start: 0, end: 1 }, { start: 10, end: 12 }], 5)).toEqual({
      ids: [5, 1],
      absorbed: [[5], [1]],
      nextId: 6,
    });
  });

  it('when two merge, the first id stays and the other is absorbed (its note is joined)', () => {
    const prev = [
      { id: 1, start: 10, end: 12 },
      { id: 2, start: 13, end: 15 },
    ];
    expect(carryIds(prev, [{ start: 10, end: 15 }], 3)).toEqual({ ids: [1], absorbed: [[1, 2]], nextId: 3 });
  });

  it('when one splits, the first part keeps the id', () => {
    const prev = [{ id: 1, start: 10, end: 20 }];
    expect(carryIds(prev, [{ start: 10, end: 12 }, { start: 15, end: 20 }], 2).ids).toEqual([1, 2]);
  });
});

describe('revertGroup (take back one draft suggestion)', () => {
  it('restores struck text and drops inserted text for that suggestion only', () => {
    const segs: Seg[] = [
      { kind: 'keep', text: 'pay within ' },
      { kind: 'del', text: '30' },
      { kind: 'ins', text: '45' },
      { kind: 'keep', text: ' days to the ' },
      { kind: 'del', text: 'Provider' },
      { kind: 'ins', text: 'Vendor' },
      { kind: 'keep', text: '.' },
    ];
    const [first, second] = groupSuggestions(segs);
    const { segs: after, caret } = revertGroup(segs, first);
    expect(toProposedText(after)).toBe('pay within 30 days to the Vendor.');
    expect(toBaseText(after)).toBe(toBaseText(segs)); // the base text never changes
    expect(groupSuggestions(after)).toHaveLength(1);
    expect(caret).toBe('pay within '.length);
    expect(toProposedText(revertGroup(segs, second).segs)).toBe('pay within 45 days to the Provider.');
  });
});
