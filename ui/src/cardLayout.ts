// Comment cards beside the text they refer to, like a shared document's margin.
//
// Each card wants to sit level with its change in the contract. Cards are
// placed top to bottom in that order; a card that would overlap the one above
// is pushed down just below it. The selected card wins: it sits exactly level
// with its change, and the cards above it are pushed up to make room (never
// above the top of the margin).

import { useLayoutEffect, type RefObject } from 'react';

export interface CardBox {
  key: string;
  want: number | null; // the change's top, relative to the margin; null = not in the text
  height: number;
}

export const CARD_GAP = 8;

/** Top of every card, in order. Cards with no position go after the last placed card. */
export function stackCards(cards: CardBox[], active: string | null = null, gap = CARD_GAP): Map<string, number> {
  const order = [...cards].sort((a, b) => (a.want ?? Infinity) - (b.want ?? Infinity));
  const top = new Map<string, number>();

  // Downwards from the top: each card at its wish, or just below the previous one.
  let floor = 0;
  for (const c of order) {
    const t = Math.max(c.want ?? floor, floor);
    top.set(c.key, t);
    floor = t + c.height + gap;
  }

  // The selected card goes level with its change; push the ones above it up.
  const i = order.findIndex((c) => c.key === active);
  if (i < 0 || order[i].want === null) return top;
  let ceiling = Math.max(order[i].want!, 0);
  // It can only move up as far as the cards above it allow (they stop at 0).
  const above = order.slice(0, i).reduce((h, c) => h + c.height + gap, 0);
  ceiling = Math.max(ceiling, above);
  top.set(order[i].key, ceiling);
  for (let k = i - 1; k >= 0; k--) {
    const t = Math.min(top.get(order[k].key)!, ceiling - gap - order[k].height);
    top.set(order[k].key, t);
    ceiling = t;
  }
  // ... and the ones below it down, if it moved down.
  floor = top.get(order[i].key)! + order[i].height + gap;
  for (let k = i + 1; k < order.length; k++) {
    const t = Math.max(top.get(order[k].key)!, floor);
    top.set(order[k].key, t);
    floor = t + order[k].height + gap;
  }
  return top;
}

/**
 * Measure and place the cards. Every card in `margin` has data-card (its key)
 * and data-anchor (a CSS selector for its change in `text`). Tops are written
 * as the --top custom property, so the stylesheet decides whether cards are
 * positioned at all (not on narrow screens, where they simply follow the text).
 */
export function useCardLayout(
  text: RefObject<HTMLElement | null>,
  margin: RefObject<HTMLElement | null>,
  active: string | null,
  deps: unknown[],
) {
  useLayoutEffect(() => {
    const textEl = text.current;
    const marginEl = margin.current;
    if (!textEl || !marginEl) return;

    const place = () => {
      const origin = marginEl.getBoundingClientRect().top;
      const cards = [...marginEl.querySelectorAll<HTMLElement>('[data-card]')];
      const boxes = cards.map((el) => {
        const anchor = el.dataset.anchor ? textEl.querySelector(el.dataset.anchor) : null;
        return {
          key: el.dataset.card!,
          want: anchor ? anchor.getBoundingClientRect().top - origin : null,
          height: el.offsetHeight,
        };
      });
      const tops = stackCards(boxes, active);
      let bottom = 0;
      cards.forEach((el, i) => {
        const t = tops.get(boxes[i].key) ?? 0;
        el.style.setProperty('--top', `${Math.round(t)}px`);
        bottom = Math.max(bottom, t + boxes[i].height);
      });
      marginEl.style.setProperty('--height', `${Math.round(bottom)}px`);
    };

    place();
    // Text reflows (window width, fonts loading) and cards grow (editing a note).
    const observer = new ResizeObserver(place);
    observer.observe(textEl);
    for (const el of marginEl.querySelectorAll('[data-card]')) observer.observe(el);
    return () => observer.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text, margin, active, ...deps]);
}
