import { describe, expect, it } from 'vitest';
import { replaceRange, toProposedText } from './suggestModel';
import { draftReducer, initialDraft, type DraftState } from './useSuggestDraft';

/** Type `text` into the draft at display range [from, to), at time `now`. */
function type(state: DraftState, from: number, to: number, text: string, now: number): DraftState {
  return draftReducer(state, {
    type: 'edit',
    result: replaceRange(state.segs, from, to, text),
    kind: 'insertText',
    now,
    range: { from, to },
  });
}

const undo = (state: DraftState) => draftReducer(state, { type: 'undo' });

describe('undo steps', () => {
  it('merges continuous typing at the caret into one step', () => {
    let s = initialDraft('hello world');
    s = type(s, 0, 0, 'A', 1000);
    s = type(s, 1, 1, 'B', 1200); // continues right where the caret was
    expect(toProposedText(s.segs)).toBe('ABhello world');
    expect(toProposedText(undo(s).segs)).toBe('hello world');
  });

  it('starts a new step when typing somewhere else, even within a second', () => {
    let s = initialDraft('hello world');
    s = type(s, 0, 0, 'A', 1000);
    s = type(s, 12, 12, 'Z', 1100); // far away: a different change
    expect(toProposedText(s.segs)).toBe('Ahello worldZ');
    s = undo(s);
    expect(toProposedText(s.segs)).toBe('Ahello world'); // only the second change is undone
    expect(toProposedText(undo(s).segs)).toBe('hello world');
  });

  it('starts a new step when typing over a selection', () => {
    let s = initialDraft('hello world');
    s = type(s, 0, 0, 'A', 1000);
    s = type(s, 1, 6, 'H', 1100); // replaces the selection "hello" right after the caret
    s = undo(s);
    expect(toProposedText(s.segs)).toBe('Ahello world');
  });

  it('starts a new step after a pause', () => {
    let s = initialDraft('hello world');
    s = type(s, 0, 0, 'A', 1000);
    s = type(s, 1, 1, 'B', 3000);
    expect(toProposedText(undo(s).segs)).toBe('Ahello world');
  });
});

describe('remove one draft suggestion', () => {
  it('puts the text back, keeps the other suggestion and its note, and can be undone', () => {
    let s = initialDraft('hello world');
    s = type(s, 0, 0, 'A', 1000);
    s = type(s, 12, 12, 'Z', 5000);
    const [first, second] = s.ids;
    s = draftReducer(s, { type: 'note', id: second, text: 'keep me' });
    s = draftReducer(s, { type: 'remove', id: first });
    expect(toProposedText(s.segs)).toBe('hello worldZ');
    expect(s.ids).toEqual([second]);
    expect(s.notes[second]).toBe('keep me');
    expect(toProposedText(undo(s).segs)).toBe('Ahello worldZ');
  });
});
