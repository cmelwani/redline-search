import { useEffect, useLayoutEffect, useRef, type Dispatch, type RefObject } from 'react';
import {
  applyDelete,
  deletionRange,
  replaceRange,
  toDisplayText,
  type EditResult,
} from '../suggestModel';
import { layoutSurface, type PendingMark } from '../overlay';
import type { Range } from '../text';
import type { DraftAction, DraftState, Selection } from '../useSuggestDraft';

interface Props {
  state: DraftState;
  dispatch: Dispatch<DraftAction>;
  rootRef: RefObject<HTMLDivElement | null>;
  pending: PendingMark[]; // submitted suggestions, drawn inline (not editable)
  flash: Range | null; // base range to highlight once (a search hit)
  activeDraft: number | null;
  activeSuggestion: string | null;
  focusTick: number; // bump to focus the surface (and put the caret at state.selection)
  // The caret entered (or left) a draft suggestion or a pending one, or a pending one was clicked.
  onCaret: (draft: number | null, suggestion: string | null) => void;
}

/**
 * The contract, always in suggesting mode (like a shared document): click
 * anywhere and type; what you add or delete becomes a draft suggestion,
 * drawn as tracked changes. Pending (submitted) suggestions are drawn inline
 * too, but their inserted text is not base text: it is not editable and has
 * no display offset, so it never enters the caret maths.
 *
 * The browser never edits this DOM: every `beforeinput` is cancelled and
 * turned into a model operation (suggestModel.ts), then the paper is redrawn
 * from the model and the caret put back by offset. Drawn with plain DOM calls
 * (textContent, never HTML), not React children, because the browser does
 * write into it during IME composition, and a full redraw from the model is
 * the simplest way to throw that away safely.
 */
export default function SuggestSurface({
  state,
  dispatch,
  rootRef,
  pending,
  flash,
  activeDraft,
  activeSuggestion,
  focusTick,
  onCaret,
}: Props) {
  const stateRef = useRef(state);
  stateRef.current = state;
  const caretRef = useRef(onCaret);
  caretRef.current = onCaret;
  const composing = useRef<Selection | null>(null);
  const focused = useRef(0);
  const active = useRef({ activeDraft, activeSuggestion });
  active.current = { activeDraft, activeSuggestion };

  // Redraw after every model change, then restore the caret.
  useLayoutEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    draw(root, state, pending, flash);
    markActive(root, active.current.activeDraft, active.current.activeSuggestion);
    if (focusTick !== focused.current) {
      focused.current = focusTick;
      root.focus({ preventScroll: true });
    }
    if (document.activeElement === root) setSelection(root, state.selection);
  }, [state.tick, pending, flash, focusTick]);

  useEffect(() => {
    if (rootRef.current) markActive(rootRef.current, activeDraft, activeSuggestion);
  }, [activeDraft, activeSuggestion]);

  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;

    const edit = (result: EditResult, kind: string, range?: { from: number; to: number }) =>
      dispatch({ type: 'edit', result, kind, now: Date.now(), range });

    const onBeforeInput = (e: InputEvent) => {
      // IME: the browser draws the composition; it is committed at compositionend.
      if (e.isComposing || e.inputType === 'insertCompositionText') return;
      e.preventDefault();
      if (e.inputType === 'insertFromComposition' || e.inputType === 'deleteCompositionText') return;
      const { segs } = stateRef.current;
      const sel = readSelection(root) ?? stateRef.current.selection;
      const type = e.inputType;

      if (type === 'historyUndo') return dispatch({ type: 'undo' });
      if (type === 'historyRedo') return dispatch({ type: 'redo' });

      if (type === 'insertText' || type === 'insertReplacementText') {
        const text = e.data ?? e.dataTransfer?.getData('text/plain') ?? '';
        const target = type === 'insertReplacementText' ? targetRange(root, e) : null;
        const range = target ?? sel;
        return edit(replaceRange(segs, range.from, range.to, text), 'insertText', range);
      }
      if (type === 'insertParagraph' || type === 'insertLineBreak') {
        return edit(replaceRange(segs, sel.from, sel.to, '\n'), type);
      }
      if (type.startsWith('delete')) {
        const direction = type.includes('Forward') ? 'forward' : 'backward';
        if (sel.from !== sel.to) return edit(applyDelete(segs, sel.from, sel.to, direction), type);
        // A collapsed target (e.g. the browser targeting a pending insertion,
        // which has no offsets) falls back to our own range.
        const target = targetRange(root, e);
        const range =
          target && target.from !== target.to
            ? target
            : deletionRange(toDisplayText(segs), sel.from, direction, type.includes('Word') ? 'word' : 'char');
        if (range.from === range.to) return;
        return edit(applyDelete(segs, range.from, range.to, direction), type);
      }
      // Anything else (formatting, drag and drop) is ignored: this is plain text.
    };

    const onPaste = (e: ClipboardEvent) => {
      e.preventDefault();
      const text = (e.clipboardData?.getData('text/plain') ?? '').replace(/\r\n?/g, '\n');
      const sel = readSelection(root) ?? stateRef.current.selection;
      if (text) edit(replaceRange(stateRef.current.segs, sel.from, sel.to, text), 'insertFromPaste');
    };

    const onCut = (e: ClipboardEvent) => {
      e.preventDefault();
      const sel = readSelection(root);
      if (!sel || sel.from === sel.to) return;
      const { segs } = stateRef.current;
      e.clipboardData?.setData('text/plain', toDisplayText(segs).slice(sel.from, sel.to));
      edit(applyDelete(segs, sel.from, sel.to), 'deleteByCut');
    };

    const onKeyDown = (e: KeyboardEvent) => {
      const mod = e.metaKey || e.ctrlKey;
      const key = e.key.toLowerCase();
      if (mod && key === 'z') {
        e.preventDefault();
        dispatch({ type: e.shiftKey ? 'redo' : 'undo' });
      } else if (mod && key === 'y') {
        e.preventDefault();
        dispatch({ type: 'redo' });
      }
    };

    const onCompositionStart = () => {
      composing.current = readSelection(root) ?? stateRef.current.selection;
    };
    const onCompositionEnd = (e: CompositionEvent) => {
      const sel = composing.current ?? stateRef.current.selection;
      composing.current = null;
      if (e.data) edit(replaceRange(stateRef.current.segs, sel.from, sel.to, e.data), 'insertText');
      else dispatch({ type: 'redraw', selection: sel }); // cancelled: throw away what the IME drew
    };

    const block = (e: Event) => e.preventDefault();

    const onSelectionChange = () => {
      const sel = window.getSelection();
      if (!sel || sel.rangeCount === 0 || !root.contains(sel.anchorNode)) return;
      const el = (sel.anchorNode?.nodeType === Node.TEXT_NODE ? sel.anchorNode.parentElement : sel.anchorNode) as
        | HTMLElement
        | null;
      const group = el?.closest<HTMLElement>('[data-group]');
      caretRef.current(group ? Number(group.dataset.group) : null, el?.closest<HTMLElement>('[data-sug]')?.dataset.sug ?? null);
    };

    // A pending insertion holds no caret, so a click on it selects it directly.
    const onClick = (e: MouseEvent) => {
      const sug = (e.target as HTMLElement | null)?.closest<HTMLElement>('[data-sug]')?.dataset.sug;
      if (sug) caretRef.current(null, sug);
    };

    root.addEventListener('beforeinput', onBeforeInput);
    root.addEventListener('paste', onPaste);
    root.addEventListener('cut', onCut);
    root.addEventListener('keydown', onKeyDown);
    root.addEventListener('compositionstart', onCompositionStart);
    root.addEventListener('compositionend', onCompositionEnd);
    root.addEventListener('drop', block);
    root.addEventListener('dragstart', block);
    root.addEventListener('click', onClick);
    document.addEventListener('selectionchange', onSelectionChange);
    return () => {
      root.removeEventListener('beforeinput', onBeforeInput);
      root.removeEventListener('paste', onPaste);
      root.removeEventListener('cut', onCut);
      root.removeEventListener('keydown', onKeyDown);
      root.removeEventListener('compositionstart', onCompositionStart);
      root.removeEventListener('compositionend', onCompositionEnd);
      root.removeEventListener('drop', block);
      root.removeEventListener('dragstart', block);
      root.removeEventListener('click', onClick);
      document.removeEventListener('selectionchange', onSelectionChange);
    };
  }, [dispatch, rootRef]);

  return (
    <div
      ref={rootRef}
      className="paper paper-suggest"
      contentEditable
      suppressContentEditableWarning
      spellCheck={false}
      role="textbox"
      aria-multiline="true"
      aria-label="Contract text. Type anywhere to suggest a change."
    />
  );
}

// ---------- Drawing ----------

/**
 * One <span> per piece (see layoutSurface). Draft pieces carry data-off (their
 * display offset, UTF-16) so a DOM selection maps straight back to the model,
 * and data-group when they belong to a draft suggestion. Base text struck by a
 * pending suggestion carries data-sug. A pending insertion is not editable and
 * has no data-off: only data-at, the offset a caret next to it maps to.
 */
function draw(root: HTMLElement, state: DraftState, pending: PendingMark[], flash: Range | null) {
  const { segs, groups, ids } = state;
  const groupOf: (number | undefined)[] = [];
  groups.forEach((g, i) => {
    for (let k = g.firstSeg; k <= g.lastSeg; k++) groupOf[k] = ids[i];
  });

  const nodes: Node[] = [];
  let off = 0;
  for (const p of layoutSurface(segs, groupOf, pending, flash)) {
    const span = document.createElement('span');
    span.textContent = p.text;
    if (p.kind === 'pending') {
      span.className = `sug-ins ${p.author}`;
      span.contentEditable = 'false';
      span.dataset.sug = p.sug;
      span.dataset.at = String(p.at);
    } else {
      const cls = [p.kind === 'ins' ? 'sg-ins' : p.kind === 'del' ? 'sg-del' : 'sg-keep'];
      if (p.sug) cls.push('sug-del', p.author ?? 'agent');
      if (p.flash) cls.push('flash');
      span.className = cls.join(' ');
      span.dataset.off = String(p.off);
      if (p.group !== undefined) span.dataset.group = String(p.group);
      if (p.sug) span.dataset.sug = p.sug;
      off = p.off + p.text.length;
    }
    nodes.push(span);
  }
  // A final line break needs something after it to show (and hold the caret).
  const display = toDisplayText(segs);
  if (display === '' || display.endsWith('\n')) {
    const br = document.createElement('br');
    br.dataset.filler = '';
    nodes.push(br);
  }
  root.replaceChildren(...nodes);
  root.dataset.len = String(off);
}

function markActive(root: HTMLElement, draft: number | null, sug: string | null) {
  for (const el of root.querySelectorAll('.active')) el.classList.remove('active');
  const selector = [
    draft !== null ? `[data-group="${draft}"]` : '',
    sug !== null ? `[data-sug="${CSS.escape(sug)}"]` : '',
  ]
    .filter(Boolean)
    .join(',');
  if (selector) for (const el of root.querySelectorAll(selector)) el.classList.add('active');
}

// ---------- DOM selection <-> display offsets ----------

function pointToOffset(root: HTMLElement, node: Node, offset: number): number {
  const total = Number(root.dataset.len ?? 0);
  if (node === root) {
    for (let i = offset; i < root.childNodes.length; i++) {
      const child = root.childNodes[i] as HTMLElement;
      if (child.dataset?.off !== undefined) return Number(child.dataset.off);
      if (child.dataset?.at !== undefined) return Number(child.dataset.at);
    }
    return total;
  }
  const el = (node.nodeType === Node.TEXT_NODE ? node.parentElement : node) as HTMLElement | null;
  const pendingIns = el?.closest<HTMLElement>('[data-at]');
  if (pendingIns && root.contains(pendingIns)) return Number(pendingIns.dataset.at);
  const span = el?.closest<HTMLElement>('[data-off]');
  if (!span || !root.contains(span)) return total;
  const start = Number(span.dataset.off);
  if (node.nodeType === Node.TEXT_NODE) return start + offset;
  return offset === 0 ? start : start + (span.textContent ?? '').length;
}

function readSelection(root: HTMLElement): Selection | null {
  const sel = window.getSelection();
  if (!sel || sel.rangeCount === 0) return null;
  const r = sel.getRangeAt(0);
  if (!root.contains(r.startContainer) || !root.contains(r.endContainer)) return null;
  const a = pointToOffset(root, r.startContainer, r.startOffset);
  const b = pointToOffset(root, r.endContainer, r.endOffset);
  return { from: Math.min(a, b), to: Math.max(a, b) };
}

/** The range the browser says this input would change (e.g. one grapheme for Backspace). */
function targetRange(root: HTMLElement, e: InputEvent): Selection | null {
  const [r] = e.getTargetRanges?.() ?? [];
  if (!r || !root.contains(r.startContainer) || !root.contains(r.endContainer)) return null;
  const a = pointToOffset(root, r.startContainer, r.startOffset);
  const b = pointToOffset(root, r.endContainer, r.endOffset);
  return { from: Math.min(a, b), to: Math.max(a, b) };
}

function offsetToPoint(root: HTMLElement, off: number): [Node, number] {
  const spans = root.querySelectorAll<HTMLElement>('span[data-off]');
  const total = Number(root.dataset.len ?? 0);
  if (off >= total) {
    const filler = root.querySelector('br[data-filler]');
    if (filler) return [root, Array.prototype.indexOf.call(root.childNodes, filler)];
  }
  for (const span of spans) {
    const start = Number(span.dataset.off);
    const text = span.firstChild;
    const len = text?.textContent?.length ?? 0;
    if (text && off >= start && off <= start + len) return [text, off - start];
  }
  return [root, root.childNodes.length];
}

function setSelection(root: HTMLElement, { from, to }: Selection) {
  const sel = window.getSelection();
  if (!sel) return;
  const range = document.createRange();
  const [a, ao] = offsetToPoint(root, from);
  range.setStart(a, ao);
  const [b, bo] = from === to ? [a, ao] : offsetToPoint(root, to);
  range.setEnd(b, bo);
  sel.removeAllRanges();
  sel.addRange(range);
}

/** Scroll a draft suggestion (by id) or a pending one (by suggestion id) into view. */
export function scrollToChange(root: HTMLElement | null, selector: { draft: number } | { sug: string }) {
  const q = 'draft' in selector ? `[data-group="${selector.draft}"]` : `[data-sug="${CSS.escape(selector.sug)}"]`;
  root?.querySelector(q)?.scrollIntoView({ block: 'center', behavior: 'smooth' });
}
