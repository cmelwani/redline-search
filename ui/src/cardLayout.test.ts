import { describe, expect, it } from 'vitest';
import { stackCards } from './cardLayout';

const card = (key: string, want: number | null, height = 50) => ({ key, want, height });
const tops = (m: Map<string, number>) => Object.fromEntries(m);

describe('stackCards', () => {
  it('puts each card level with its change when there is room', () => {
    expect(tops(stackCards([card('a', 0), card('b', 200)], null, 10))).toEqual({ a: 0, b: 200 });
  });

  it('pushes a card down below the one above it instead of overlapping', () => {
    // b wants 30, but a ends at 50 (+ gap 10)
    expect(tops(stackCards([card('a', 0), card('b', 30)], null, 10))).toEqual({ a: 0, b: 60 });
  });

  it('orders by position in the text, not by input order', () => {
    expect(tops(stackCards([card('b', 30), card('a', 0)], null, 10))).toEqual({ a: 0, b: 60 });
  });

  it('puts cards with no position in the text after the others', () => {
    expect(tops(stackCards([card('x', null), card('a', 100)], null, 10))).toEqual({ a: 100, x: 160 });
  });

  it('puts the selected card level with its change, pushing the cards above it up', () => {
    // Without selection b would be pushed to 60; selected, it sits at 30 and a moves up.
    const m = stackCards([card('a', 0, 20), card('b', 30)], 'b', 10);
    expect(m.get('b')).toBe(30);
    expect(m.get('a')).toBe(0); // 30 - 10 - 20 = 0: just fits
  });

  it('never pushes cards above the top of the margin', () => {
    // b wants 10, but a (50 high) must stay at >= 0, so b goes to 60
    const m = stackCards([card('a', 0), card('b', 10)], 'b', 10);
    expect(tops(m)).toEqual({ a: 0, b: 60 });
  });

  it('pushes the cards below a selected card down if needed', () => {
    const m = stackCards([card('a', 0), card('b', 100), card('c', 120)], 'b', 10);
    expect(tops(m)).toEqual({ a: 0, b: 100, c: 160 });
  });
});
