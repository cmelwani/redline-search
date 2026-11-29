import { describe, expect, it } from 'vitest';
import { layoutSurface, type PendingMark } from './overlay';
import { fromBase, type Seg } from './suggestModel';

const text = 'pay in 30 days';
const mark = (id: string, start: number, end: number, replacement: string): PendingMark => ({
  id,
  start,
  end,
  replacement,
  authorType: 'agent',
});

const summary = (segs: Seg[], pending: PendingMark[], groupOf: (number | undefined)[] = []) =>
  layoutSurface(segs, groupOf, pending).map((p) =>
    p.kind === 'pending' ? ['pending', p.text, p.sug, p.at] : [p.kind, p.text, p.sug, p.off],
  );

describe('layoutSurface', () => {
  it('strikes the range and adds the replacement right after it, without a display offset of its own', () => {
    expect(summary(fromBase(text), [mark('s1', 7, 9, '60')])).toEqual([
      ['keep', 'pay in ', undefined, 0],
      ['keep', '30', 's1', 7],
      ['pending', '60', 's1', 9],
      ['keep', ' days', undefined, 9],
    ]);
  });

  it('draws a pure insertion at its point, at the very start, and at the very end', () => {
    const pieces = layoutSurface(fromBase(text), [], [mark('z', 0, 0, '> '), mark('a', 3, 3, ' all'), mark('b', 14, 14, '.')]);
    expect(pieces.map((p) => p.text)).toEqual(['> ', 'pay', ' all', ' in 30 days', '.']);
  });

  it('an insertion at the start of another suggestion comes first', () => {
    const pieces = layoutSurface(fromBase(text), [], [mark('r', 7, 9, '45'), mark('i', 7, 7, 'only ')]);
    expect(pieces.map((p) => p.text)).toEqual(['pay in ', 'only ', '30', '45', ' days']);
  });

  it('counts base positions in code points and display offsets in UTF-16', () => {
    expect(summary(fromBase('😀 pay 45 days'), [mark('s', 2, 8, 'owe 60')])).toEqual([
      ['keep', '😀 ', undefined, 0],
      ['keep', 'pay 45', 's', 3],
      ['pending', 'owe 60', 's', 9],
      ['keep', ' days', undefined, 9],
    ]);
  });

  it('keeps draft insertions in the display offsets and pending positions in the base', () => {
    // Draft: "pay " + ins "only " + "in 30 days"; pending replaces "30" (base 7..9).
    const segs: Seg[] = [
      { kind: 'keep', text: 'pay ' },
      { kind: 'ins', text: 'only ' },
      { kind: 'keep', text: 'in 30 days' },
    ];
    expect(summary(segs, [mark('s', 7, 9, '60')], [undefined, 1, undefined])).toEqual([
      ['keep', 'pay ', undefined, 0],
      ['ins', 'only ', undefined, 4],
      ['keep', 'in ', undefined, 9],
      ['keep', '30', 's', 12],
      ['pending', '60', 's', 14],
      ['keep', ' days', undefined, 14],
    ]);
    expect(layoutSurface(segs, [undefined, 1, undefined], [])[1]).toMatchObject({ group: 1 });
  });

  it('keeps a flash range split out', () => {
    const pieces = layoutSurface(fromBase(text), [], [], { start: 0, end: 3 });
    expect(pieces.map((p) => [p.text, p.kind !== 'pending' && p.flash])).toEqual([
      ['pay', true],
      [' in 30 days', false],
    ]);
  });
});
