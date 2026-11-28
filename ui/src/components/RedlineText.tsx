import type { Ref } from 'react';
import { utf16ToCp, type Range, type Segment } from '../text';

interface Props {
  segments: Segment[];
  activeChange: number | null;
  containerRef: Ref<HTMLDivElement>;
  onMouseUp: () => void;
}

/**
 * The contract, rendered from segments. Every current-text span carries
 * data-start (its position in code points), which is how a selection is
 * mapped back to API positions. Deleted text is <del>: no data-start, and
 * user-select: none in CSS, so it is never part of a selection.
 *
 * React escapes all of this text; contract text is untrusted.
 */
export default function RedlineText({ segments, activeChange, containerRef, onMouseUp }: Props) {
  return (
    <div className="paper" ref={containerRef} onMouseUp={onMouseUp}>
      {segments.map((s, i) => {
        const active = s.kind !== 'text' && s.change === activeChange ? 'active' : '';
        if (s.kind === 'del') {
          return (
            <del key={i} className={active || undefined} data-change={s.change}>
              {s.text}
            </del>
          );
        }
        const className = [s.flash ? 'flash' : '', active].filter(Boolean).join(' ') || undefined;
        if (s.kind === 'ins') {
          return (
            <ins key={i} className={className} data-start={s.start} data-change={s.change}>
              {s.text}
            </ins>
          );
        }
        return (
          <span key={i} className={className} data-start={s.start}>
            {s.text}
          </span>
        );
      })}
    </div>
  );
}

/** The current selection inside `root` as a code point range, or null. */
export function selectionToRange(
  root: HTMLElement,
  docLength: number,
): (Range & { rect: DOMRect }) | null {
  const sel = window.getSelection();
  if (!sel || sel.rangeCount === 0 || sel.isCollapsed) return null;
  const range = sel.getRangeAt(0);
  if (!root.contains(range.commonAncestorContainer)) return null;
  const start = boundaryToCp(root, range.startContainer, range.startOffset, docLength);
  const end = boundaryToCp(root, range.endContainer, range.endOffset, docLength);
  return end > start ? { start, end, rect: range.getBoundingClientRect() } : null;
}

/**
 * One end of a DOM selection as a code point position.
 *
 * Usual case: the boundary is inside a segment's text node, so the answer is
 * that segment's data-start plus the offset converted from UTF-16 units.
 * Otherwise (boundary between elements, or inside deleted text) it is the
 * start of the first current-text segment at or after the boundary.
 */
function boundaryToCp(root: HTMLElement, node: Node, offset: number, docLength: number): number {
  const segment =
    node.nodeType === Node.TEXT_NODE ? node.parentElement?.closest<HTMLElement>('[data-start]') : null;
  if (segment && root.contains(segment)) {
    return Number(segment.dataset.start) + utf16ToCp(node.textContent ?? '', offset);
  }
  const point = document.createRange();
  point.setStart(node, offset);
  for (const el of root.querySelectorAll<HTMLElement>('[data-start]')) {
    if (point.comparePoint(el, 0) >= 0) return Number(el.dataset.start);
  }
  return docLength;
}
