import { useEffect, useRef, useState } from 'react';
import { REVIEWER_NAME } from '../reviewer';
import { fullTime, timeAgo } from '../time';
import type { Suggestion } from '../types';
import type { IdentifiedDraft } from '../useSuggestDraft';
import AuthorBadge from './AuthorBadge';

/** Quoted text longer than this (code points) is cut, with "Show all". */
const QUOTE_LIMIT = 140;

type Kind = 'insert' | 'delete' | 'replace';

export function kindOf(oldText: string, replacement: string): Kind {
  return oldText === '' ? 'insert' : replacement === '' ? 'delete' : 'replace';
}

const VERBS = {
  present: { insert: 'Add', delete: 'Delete', replace: 'Replace' },
  past: { insert: 'Added', delete: 'Deleted', replace: 'Replaced' },
} as const;

/**
 * A change in words, like a shared document's suggestion cards:
 *   Replace: "old" with: "new"     Delete: "old"     Add: "new"
 * The old text is muted and struck through; the new text is plain text.
 */
export function ChangeText({
  oldText,
  newText,
  tense = 'present',
}: {
  oldText: string;
  newText: string;
  tense?: keyof typeof VERBS;
}) {
  const kind = kindOf(oldText, newText);
  const verb = VERBS[tense][kind];
  return (
    <div className="change-text">
      {kind === 'insert' ? (
        <p>
          <span className="verb">{verb}</span> <Quote text={newText} />
        </p>
      ) : (
        <p>
          <span className="verb">{verb}</span> <Quote text={oldText} struck />
        </p>
      )}
      {kind === 'replace' && (
        <p>
          <span className="verb">with</span> <Quote text={newText} />
        </p>
      )}
    </div>
  );
}

/** "text" in quotes, cut at QUOTE_LIMIT with an inline Show all / Show less. */
function Quote({ text, struck = false }: { text: string; struck?: boolean }) {
  const [all, setAll] = useState(false);
  if (text.trim() === '') return <span className="muted">{visible(text)}</span>;
  const chars = Array.from(text);
  const long = chars.length > QUOTE_LIMIT;
  const shown = long && !all ? `${chars.slice(0, QUOTE_LIMIT).join('').trimEnd()}…` : text;
  return (
    <>
      “{struck ? <del>{shown}</del> : <span className="new">{shown}</span>}”
      {long && (
        <>
          {' '}
          <button
            type="button"
            className="link more"
            aria-expanded={all}
            onClick={(e) => {
              e.stopPropagation();
              setAll(!all);
            }}
          >
            {all ? 'Show less' : 'Show all'}
          </button>
        </>
      )}
    </>
  );
}

/** Whitespace-only text (common when editing the whole document) gets a label, or it is invisible. */
export function visible(text: string): string {
  if (text.trim() !== '') return text;
  return text.includes('\n') ? '(line break)' : '(space)';
}

// ---------- The note on a card: plain text, a text box only while editing ----------

interface NoteProps {
  value: string;
  onChange: (text: string) => void;
  onDone?: () => void; // when editing ends (pending suggestions save here)
  disabled?: boolean;
}

function Note({ value, onChange, onDone, disabled = false }: NoteProps) {
  const [editing, setEditing] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (editing) box.current?.focus();
  }, [editing]);

  if (editing) {
    return (
      <textarea
        ref={box}
        className="note-box"
        rows={2}
        maxLength={2000}
        value={value}
        disabled={disabled}
        placeholder="Why this change?"
        aria-label="Note"
        onClick={(e) => e.stopPropagation()}
        onChange={(e) => onChange(e.target.value)}
        onBlur={() => {
          setEditing(false);
          onDone?.();
        }}
        onKeyDown={(e) => {
          if (e.key === 'Escape' || (e.key === 'Enter' && (e.metaKey || e.ctrlKey))) box.current?.blur();
        }}
      />
    );
  }
  return (
    <button
      type="button"
      className={`note${value.trim() ? '' : ' empty'}`}
      disabled={disabled}
      onClick={(e) => {
        e.stopPropagation();
        setEditing(true);
      }}
    >
      {value.trim() || 'Add a note'}
    </button>
  );
}

/** A small square icon button (✓ accept, ✕ reject or remove). */
function IconButton({
  icon,
  label,
  tone,
  disabled,
  onClick,
}: {
  icon: '✓' | '✕';
  label: string;
  tone?: 'accept';
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      className={`icon${tone ? ` ${tone}` : ''}`}
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={(e) => {
        e.stopPropagation();
        onClick();
      }}
    >
      <span aria-hidden="true">{icon}</span>
    </button>
  );
}

// ---------- One card per unsaved draft suggestion ----------

interface DraftProps {
  draft: IdentifiedDraft;
  active: boolean;
  problem?: string; // e.g. it overlaps a pending suggestion
  onActivate: () => void;
  onNote: (text: string) => void;
  onRemove: () => void;
}

export function DraftCard({ draft, active, problem, onActivate, onNote, onRemove }: DraftProps) {
  return (
    <article
      className={`comment human draft${active ? ' active' : ''}${problem ? ' problem' : ''}`}
      data-card={`draft-${draft.id}`}
      data-anchor={`[data-group="${draft.id}"]`}
      onClick={onActivate}
    >
      <header>
        <AuthorBadge type="human" name={REVIEWER_NAME} />
        <span className="when">Draft</span>
        <span className="card-actions">
          <IconButton icon="✕" label="Remove this suggestion (puts the text back)" onClick={onRemove} />
        </span>
      </header>
      <ChangeText oldText={draft.oldText} newText={draft.replacement} />
      {problem && <p className="card-problem">{problem}</p>}
      <Note value={draft.note} onChange={onNote} />
    </article>
  );
}

// ---------- One card per pending suggestion: Accept or Reject ----------

interface PendingProps {
  suggestion: Suggestion;
  active: boolean;
  busy: boolean;
  onActivate: () => void;
  onSaveNote: (note: string) => Promise<void>;
  onAccept?: () => void; // absent for outdated suggestions: they can only be dismissed
  onReject: () => void;
}

/** Short, screen-reader friendly summary of a suggestion, for its button labels. */
function describe(s: Suggestion): string {
  const cut = (t: string) => (t.length > 40 ? `${t.slice(0, 39)}…` : t);
  const kind = kindOf(s.oldText, s.replacement);
  if (kind === 'insert') return `add "${cut(s.replacement)}"`;
  if (kind === 'delete') return `delete "${cut(s.oldText)}"`;
  return `replace "${cut(s.oldText)}" with "${cut(s.replacement)}"`;
}

export function PendingCard({ suggestion: s, active, busy, onActivate, onSaveNote, onAccept, onReject }: PendingProps) {
  const [note, setNote] = useState(s.note ?? '');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(false);
  useEffect(() => setNote(s.note ?? ''), [s.note]);
  const outdated = s.status === 'outdated';

  async function saveNote() {
    if (note.trim() === (s.note ?? '').trim()) return;
    setSaving(true);
    setSaveError(false);
    try {
      await onSaveNote(note.trim());
    } catch {
      setSaveError(true);
    } finally {
      setSaving(false);
    }
  }

  return (
    <article
      className={`comment ${s.authorType}${active ? ' active' : ''}${outdated ? ' outdated' : ''}`}
      data-card={s.id}
      data-anchor={outdated ? undefined : `[data-sug="${CSS.escape(s.id)}"]`}
      data-suggestion={s.id}
      onClick={onActivate}
    >
      <header>
        <AuthorBadge type={s.authorType} name={s.author} />
        <time className="when" title={fullTime(s.createdAt)}>
          {timeAgo(s.createdAt)}
        </time>
        <span className="card-actions">
          {onAccept && (
            <IconButton
              icon="✓"
              tone="accept"
              label={`Accept: ${describe(s)}`}
              disabled={busy}
              onClick={onAccept}
            />
          )}
          <IconButton
            icon="✕"
            label={`${onAccept ? 'Reject' : 'Dismiss'}: ${describe(s)}`}
            disabled={busy}
            onClick={onReject}
          />
        </span>
      </header>
      <ChangeText oldText={s.oldText} newText={s.replacement} />
      <Note value={note} onChange={setNote} onDone={() => void saveNote()} disabled={saving} />
      {saveError && <p className="card-problem">Couldn't save the note. Try again.</p>}
    </article>
  );
}
