import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ApiError } from '../api';
import { textareaEditToRangeChanges, toTextareaText, type RangeChange } from '../textDiff';
import type { Doc } from '../types';
import { errorMessage } from './ErrorBanner';

/** The API accepts at most this many changes in one batch. */
export const MAX_CHANGES_PER_SAVE = 500;

interface Props {
  base: Doc; // the version being edited: every change position refers to its text
  onSave: (changes: RangeChange[], reason: string) => Promise<void>; // throws on failure
  onCancel: () => void;
  onReload: () => void; // drop the draft and load the latest version
}

/**
 * "Edit document" mode: the whole contract in a textarea that looks like the
 * paper. On save the edited text is diffed against the version it started
 * from (see textDiff.ts) and sent as one batch of range changes. If the save
 * fails (e.g. someone else saved first) the draft stays in the textarea.
 */
export default function DocumentEditor({ base, onSave, onCancel, onReload }: Props) {
  const original = toTextareaText(base.text); // what the textarea holds before any edit
  const [draft, setDraft] = useState(original);
  const [reason, setReason] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [copyNote, setCopyNote] = useState('');
  const rootRef = useRef<HTMLDivElement>(null);
  const areaRef = useRef<HTMLTextAreaElement>(null);
  const dirty = draft !== original;

  async function save() {
    if (saving) return;
    const changes = textareaEditToRangeChanges(base.text, draft);
    if (changes.length === 0) {
      onCancel(); // nothing to save
      return;
    }
    if (changes.length > MAX_CHANGES_PER_SAVE) {
      setError(
        new Error(
          `These edits change ${changes.length} separate places, but one save can hold at most ` +
            `${MAX_CHANGES_PER_SAVE}. Save in smaller steps: undo some edits, save, then make the rest.`,
        ),
      );
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onSave(changes, reason.trim()); // on success the parent leaves edit mode
    } catch (e) {
      setError(e);
      setSaving(false);
    }
  }

  function cancel() {
    if (!dirty || window.confirm('Discard your unsaved edits?')) onCancel();
  }

  function reload() {
    const ok =
      !dirty ||
      window.confirm(
        'Load the latest version? Your edits here will be discarded. Copy them first if you want to keep them.',
      );
    if (ok) onReload();
  }

  async function copyDraft() {
    try {
      await navigator.clipboard.writeText(draft);
      setCopyNote('Copied.');
    } catch {
      areaRef.current?.select();
      setCopyNote('Your text is selected: press ⌘/Ctrl+C to copy it.');
    }
  }

  // ⌘/Ctrl+S saves (instead of the browser's "Save page"); Esc cancels.
  // Re-subscribed every render so the handler always sees the current draft.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
        e.preventDefault();
        void save();
      } else if (e.key === 'Escape') {
        // Only for Esc inside the editor (or on the page itself), not e.g. in the search box.
        const target = e.target as Node | null;
        if (target && target !== document.body && !rootRef.current?.contains(target)) return;
        e.preventDefault();
        cancel();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  // Closing or reloading the tab with unsaved edits asks first.
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = ''; // older browsers need this to show the prompt
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  // The textarea grows with its content, like the paper, so the page scrolls, not the box.
  useLayoutEffect(() => {
    const el = areaRef.current;
    if (!el) return;
    const fit = () => {
      const y = window.scrollY; // shrinking to "auto" for a moment must not move the page
      el.style.height = 'auto';
      el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`;
      if (window.scrollY !== y) window.scrollTo(0, y);
    };
    fit();
    window.addEventListener('resize', fit); // a new width changes the wrapping
    return () => window.removeEventListener('resize', fit);
  }, [draft]);

  useEffect(() => {
    areaRef.current?.focus({ preventScroll: true });
  }, []);

  const conflict = error instanceof ApiError && error.errorCode === 'VERSION_CONFLICT';
  const current = conflict ? error.details?.currentVersion : undefined;

  return (
    <div className="editor" ref={rootRef}>
      <div className="edit-bar">
        <div className="edit-bar-row">
          <span className={dirty ? 'edit-status dirty' : 'edit-status'}>
            {saving ? 'Saving…' : dirty ? 'Unsaved changes' : `Editing v${base.version}`}
          </span>
          <label className="edit-reason">
            <span>Reason</span>
            <input
              value={reason}
              maxLength={2000}
              placeholder="Optional"
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <span className="muted hint">⌘/Ctrl+S to save · Esc to cancel</span>
          <button type="button" onClick={cancel} disabled={saving}>
            Cancel
          </button>
          <button type="button" className="primary" onClick={() => void save()} disabled={saving}>
            {saving ? 'Saving…' : 'Save changes'}
          </button>
        </div>

        {error !== null && (
          <div className="banner" role="alert">
            <span>
              {conflict
                ? `Someone saved a newer version while you were editing${
                    typeof current === 'number' ? ` (the contract is now at v${current})` : ''
                  }. Nothing was saved and your edits are still here. Copy your text, load the latest version, then make your edits again.`
                : errorMessage(error)}
              {copyNote && <span className="muted"> {copyNote}</span>}
            </span>
            <span className="banner-actions">
              {conflict ? (
                <>
                  <button type="button" className="small" onClick={() => void copyDraft()}>
                    Copy my text
                  </button>
                  <button type="button" className="primary small" onClick={reload}>
                    Load latest
                  </button>
                </>
              ) : (
                <button type="button" className="link" onClick={() => setError(null)}>
                  Dismiss
                </button>
              )}
            </span>
          </div>
        )}
      </div>

      <textarea
        ref={areaRef}
        className="paper paper-edit"
        aria-label="Contract text"
        value={draft}
        onChange={(e) => {
          setDraft(e.target.value);
          setCopyNote('');
        }}
      />
    </div>
  );
}
