// State of one Suggest-mode draft: the segments, undo/redo, the grouped
// suggestions with stable ids, and a note per suggestion.
//
// A plain reducer, so every change goes through one place: an edit replaces
// the segments, regroups them, and carries each suggestion's id (and so its
// note) over to the suggestion it became (see carryIds).
import { useMemo, useReducer } from 'react';
import {
  carryIds,
  fromBase,
  groupSuggestions,
  revertGroup,
  type DraftSuggestion,
  type EditResult,
  type Seg,
} from './suggestModel';

export interface Selection {
  from: number; // display offsets (UTF-16)
  to: number;
}

interface Snapshot {
  segs: Seg[];
  selection: Selection;
  groups: DraftSuggestion[];
  ids: number[];
  notes: Record<number, string>;
}

export interface DraftState extends Snapshot {
  tick: number; // bumps whenever the surface must redraw and put the caret back
  nextId: number;
  undo: Snapshot[];
  redo: Snapshot[];
  // The last edit, for merging keystrokes into one undo step: its kind, its time,
  // and where it left the caret.
  last: { kind: string; at: number; caret: number } | null;
}

export type DraftAction =
  // `range` is the selection the edit replaced (display offsets), when known.
  | { type: 'edit'; result: EditResult; kind: string; now: number; range?: { from: number; to: number } }
  | { type: 'undo' }
  | { type: 'redo' }
  | { type: 'note'; id: number; text: string }
  | { type: 'remove'; id: number } // take back one draft suggestion (undoable)
  | { type: 'redraw'; selection: Selection }
  | { type: 'reset'; base: string; selection?: Selection }; // start a new draft

const UNDO_LIMIT = 200;
const MERGE_TYPING_MS = 1000;

export function initialDraft(base: string, selection: Selection = { from: 0, to: 0 }): DraftState {
  return {
    segs: fromBase(base),
    selection,
    groups: [],
    ids: [],
    notes: {},
    tick: 0,
    nextId: 1,
    undo: [],
    redo: [],
    last: null,
  };
}

const snapshot = (s: DraftState): Snapshot => ({
  segs: s.segs,
  selection: s.selection,
  groups: s.groups,
  ids: s.ids,
  notes: s.notes,
});

export function draftReducer(state: DraftState, action: DraftAction): DraftState {
  switch (action.type) {
    case 'edit': {
      const { segs, caret } = action.result;
      const groups = groupSuggestions(segs);
      const prev = state.groups.map((g, i) => ({ id: state.ids[i], start: g.start, end: g.end }));
      const carried = carryIds(prev, groups, state.nextId);
      const notes = { ...state.notes };
      carried.absorbed.forEach(([id, ...others]) => {
        const joined = [notes[id], ...others.map((o) => notes[o])].filter((n) => n && n.trim());
        if (others.length) notes[id] = joined.join('\n');
        others.forEach((o) => delete notes[o]);
      });
      // Typing is one undo step only while it continues where the last
      // keystroke left off, within a second. Typing over a selection, or
      // typing somewhere else, starts a new step, so Cmd+Z undoes one
      // change at a time.
      const range = action.range;
      const merge =
        action.kind === 'insertText' &&
        state.last?.kind === 'insertText' &&
        action.now - state.last.at < MERGE_TYPING_MS &&
        range !== undefined &&
        range.from === range.to &&
        range.from === state.last.caret;
      return {
        ...state,
        segs,
        groups,
        ids: carried.ids,
        nextId: carried.nextId,
        notes,
        selection: { from: caret, to: caret },
        tick: state.tick + 1,
        undo: merge ? state.undo : [...state.undo, snapshot(state)].slice(-UNDO_LIMIT),
        redo: [],
        last: { kind: action.kind, at: action.now, caret },
      };
    }
    case 'undo':
    case 'redo': {
      const from = action.type === 'undo' ? state.undo : state.redo;
      const target = from.at(-1);
      if (!target) return state;
      const rest = from.slice(0, -1);
      const current = snapshot(state);
      return {
        ...state,
        ...target,
        notes: { ...target.notes, ...state.notes }, // never lose a note typed since
        undo: action.type === 'undo' ? rest : [...state.undo, current],
        redo: action.type === 'undo' ? [...state.redo, current] : rest,
        tick: state.tick + 1,
        last: null,
      };
    }
    case 'note':
      return { ...state, notes: { ...state.notes, [action.id]: action.text } };
    case 'remove': {
      const index = state.ids.indexOf(action.id);
      if (index === -1) return state;
      // Same path as any edit, so it regroups, keeps the other notes and can be undone.
      const next = draftReducer(state, {
        type: 'edit',
        result: revertGroup(state.segs, state.groups[index]),
        kind: 'remove',
        now: 0,
      });
      const notes = { ...next.notes };
      delete notes[action.id];
      return { ...next, notes };
    }
    case 'redraw':
      return { ...state, selection: action.selection, tick: state.tick + 1 };
    case 'reset':
      return { ...initialDraft(action.base, action.selection), tick: state.tick + 1 };
  }
}

/** A draft suggestion with its stable id and note, as the panel and the submit use it. */
export interface IdentifiedDraft extends DraftSuggestion {
  id: number;
  note: string;
}

export function useSuggestDraft() {
  const [state, dispatch] = useReducer(draftReducer, undefined, () => initialDraft(''));
  const drafts = useMemo<IdentifiedDraft[]>(
    () => state.groups.map((g, i) => ({ ...g, id: state.ids[i], note: state.notes[state.ids[i]] ?? '' })),
    [state.groups, state.ids, state.notes],
  );
  return { state, dispatch, drafts };
}
