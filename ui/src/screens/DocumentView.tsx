import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { api } from '../api';
import ChangeCard from '../components/ChangeCard';
import DocumentEditor from '../components/DocumentEditor';
import EditPopover, { type Anchor } from '../components/EditPopover';
import ErrorBanner from '../components/ErrorBanner';
import Header from '../components/Header';
import HistoryList from '../components/HistoryList';
import RedlineText, { selectionToRange } from '../components/RedlineText';
import { REVIEWER_NAME } from '../reviewer';
import { markSeen } from '../seen';
import { buildSegments, cpLength, cpSlice, titleOf, type Range } from '../text';
import type { RangeChange } from '../textDiff';
import { timeAgo } from '../time';
import type { AppliedChange, Doc, DocumentNavState, HistoryEntry } from '../types';

interface Editing extends Range {
  original: string; // current text in the range
  initial: string; // prefill for the replacement box
  anchor: Anchor;
}

const POPOVER_WIDTH = 360;

/**
 * One contract as track changes: the latest batch of changes is drawn inline
 * (old text struck through, new text underlined) with a card per change in
 * the margin. Every edit is sent as a RANGE target on the current version,
 * either one selection at a time (the popover) or many at once ("Edit document").
 */
export default function DocumentView({ id }: { id: string }) {
  const location = useLocation();
  const [doc, setDoc] = useState<Doc | null>(null);
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [flash, setFlash] = useState<(Range & { edit: boolean }) | null>(null);
  const [kept, setKept] = useState<Set<string>>(() => new Set());
  const [busy, setBusy] = useState(false);
  const [activeChange, setActiveChange] = useState<number | null>(null);
  // "Edit document" mode: the version being edited, frozen when editing starts,
  // so a reload meanwhile can never shift the positions the edits refer to.
  const [editBase, setEditBase] = useState<Doc | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null); // positions the popover
  const textRef = useRef<HTMLDivElement>(null); // the rendered contract

  const load = useCallback(async () => {
    const [d, h] = await Promise.all([api.getDocument(id), api.getHistory(id)]);
    setDoc(d);
    setHistory(h.versions);
    markSeen(d.id, d.version); // opening the contract = this version is seen
    return d;
  }, [id]);

  // Load on open, and again whenever a search hit navigates here (new location.key).
  useEffect(() => {
    let cancelled = false;
    const focus = (location.state as DocumentNavState | null)?.focus;
    if (focus) {
      // A search hit is a one-time intent. The browser keeps navigation state
      // across reloads (React Router stores it in history.state.usr), so clear
      // it here, or a reload would replay an old hit against a newer version.
      window.history.replaceState({ ...window.history.state, usr: null }, '');
    }
    load().then(
      (d) => {
        if (cancelled || !focus) return;
        // The hit came from an older version: only trust it if the text is still there.
        if (focus.version !== d.version && cpSlice(d.text, focus.start, focus.end) !== focus.matchedText) {
          setError(new Error('This contract changed after you searched, so that match may have moved. Search again.'));
          return;
        }
        setFlash({ start: focus.start, end: focus.end, edit: focus.edit });
      },
      (e) => !cancelled && setError(e),
    );
    return () => {
      cancelled = true;
    };
  }, [load, location.key, location.state]);

  // After a flash range renders: scroll to it, maybe open the editor, then fade.
  useEffect(() => {
    if (!flash || !doc) return;
    const el = textRef.current?.querySelector<HTMLElement>('.flash');
    if (el) {
      el.scrollIntoView({ block: 'center', behavior: 'smooth' });
      if (flash.edit) {
        const text = cpSlice(doc.text, flash.start, flash.end);
        openEditor(flash, text, text, el.getBoundingClientRect());
      }
    }
    const timer = window.setTimeout(() => setFlash(null), 2500);
    return () => window.clearTimeout(timer);
    // Runs once per flash; `doc` is read from the render that set it.
  }, [flash]);

  // Redline only the latest batch, and only if history and text agree on the version.
  const last = history.at(-1);
  const latest = doc && last && last.version === doc.version && last.changes.length > 0 ? last : null;
  const segments = useMemo(
    () => (doc ? buildSegments(doc.text, latest?.changes ?? [], flash) : []),
    [doc, latest, flash],
  );

  function anchorFor(rect: DOMRect): Anchor {
    const box = wrapRef.current?.getBoundingClientRect();
    if (!box) return { top: 0, left: 0 };
    return {
      top: rect.bottom - box.top + 6,
      left: Math.max(0, Math.min(rect.left - box.left, box.width - POPOVER_WIDTH)),
    };
  }

  function openEditor(range: Range, original: string, initial: string, rect: DOMRect) {
    setEditing({ start: range.start, end: range.end, original, initial, anchor: anchorFor(rect) });
  }

  function onTextMouseUp() {
    if (!doc || !textRef.current) return;
    const sel = selectionToRange(textRef.current, cpLength(doc.text));
    if (!sel) return;
    const text = cpSlice(doc.text, sel.start, sel.end);
    openEditor(sel, text, text, sel.rect);
  }

  /** Replace [start, end) of the CURRENT version. A 409 means someone got there first. */
  async function submit(range: Range, replacement: string, reason: string) {
    if (!doc) return;
    setBusy(true);
    setError(null);
    try {
      await api.applyChanges(doc.id, {
        baseVersion: doc.version,
        author: REVIEWER_NAME,
        authorType: 'human',
        reason: reason || undefined,
        changes: [{ target: { start: range.start, end: range.end }, replacement }],
      });
      setEditing(null);
      await load();
      // Point at the new text so the reader keeps their place.
      const end = range.start + cpLength(replacement);
      if (end > range.start) setFlash({ start: range.start, end, edit: false });
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  function startEditing() {
    if (!doc) return;
    setEditing(null);
    setFlash(null);
    setError(null);
    window.getSelection()?.removeAllRanges();
    setEditBase(doc);
  }

  /** Save "Edit document" edits as one batch. Throws (e.g. 409) so the editor keeps the draft. */
  async function saveEdits(base: Doc, changes: RangeChange[], reason: string) {
    await api.applyChanges(base.id, {
      baseVersion: base.version,
      author: REVIEWER_NAME,
      authorType: 'human',
      reason: reason || undefined,
      changes: changes.map((c) => ({
        target: { start: c.start, end: c.end },
        replacement: c.replacement,
      })),
    });
    // Saved. Show the new version as the latest redline.
    try {
      await load();
    } catch (e) {
      setError(e);
    }
    setEditBase(null);
  }

  function editChange(c: AppliedChange) {
    if (!doc) return;
    const el = textRef.current?.querySelector<HTMLElement>(`[data-change="${c.index}"]`);
    el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    const rect = el?.getBoundingClientRect() ?? textRef.current!.getBoundingClientRect();
    const range = { start: c.newStart, end: c.newEnd };
    openEditor(range, cpSlice(doc.text, c.newStart, c.newEnd), c.newText, rect);
  }

  function undoChange(c: AppliedChange, entry: HistoryEntry) {
    // Undo is just another edit: put the old text back over the new text's range.
    const reason = `Undo: ${entry.reason ?? `change by ${entry.author ?? 'unknown author'}`}`;
    void submit({ start: c.newStart, end: c.newEnd }, c.oldText, reason.slice(0, 2000));
  }

  const keyOf = (c: AppliedChange) => `${doc?.version}:${c.index}`;
  function toggleKeep(c: AppliedChange) {
    setKept((prev) => {
      const next = new Set(prev);
      if (next.has(keyOf(c))) next.delete(keyOf(c));
      else next.add(keyOf(c));
      return next;
    });
  }

  const reload = () => {
    setError(null);
    setEditing(null);
    setEditBase(null);
    load().catch(setError);
  };

  return (
    <>
      <Header documentId={id} />
      <main className="doc-layout">
        <div className="doc-main">
          <div className="doc-heading">
            <div>
              <Link to="/" className="back">
                ← Review queue
              </Link>
              {doc && (
                <h1>
                  {titleOf(doc.text)}
                  <span className="muted">
                    {' '}
                    · v{doc.version} · updated {timeAgo(doc.updatedAt)}
                  </span>
                </h1>
              )}
            </div>
            {doc && !editBase && (
              <button type="button" onClick={startEditing} disabled={busy}>
                Edit document
              </button>
            )}
          </div>

          {error !== null && !editBase && (
            <ErrorBanner error={error} onReload={reload} onDismiss={() => setError(null)} />
          )}

          {editBase ? (
            <DocumentEditor
              key={editBase.version}
              base={editBase}
              onSave={(changes, reason) => saveEdits(editBase, changes, reason)}
              onCancel={() => setEditBase(null)}
              onReload={reload}
            />
          ) : doc ? (
            <div className="paper-wrap" ref={wrapRef}>
              <RedlineText
                segments={segments}
                activeChange={activeChange}
                containerRef={textRef}
                onMouseUp={onTextMouseUp}
              />
              {editing && (
                <EditPopover
                  key={`${doc.version}:${editing.start}-${editing.end}`}
                  anchor={editing.anchor}
                  original={editing.original}
                  initial={editing.initial}
                  busy={busy}
                  onApply={(replacement, reason) => void submit(editing, replacement, reason)}
                  onCancel={() => setEditing(null)}
                />
              )}
            </div>
          ) : (
            error === null && <p className="muted">Loading…</p>
          )}

          {doc && !editBase && (
            <p className="hint muted">
              Select any text to edit it, or use Edit document to change several places at once.
            </p>
          )}
          {history.length > 0 && <HistoryList versions={history} />}
        </div>

        <aside className="margin">
          {editBase ? (
            <>
              <h2>Editing v{editBase.version}</h2>
              <p className="muted">
                Edit the text directly. When you save, each passage you changed becomes one change in a
                new version, marked as yours. Redline marks are hidden while you edit.
              </p>
            </>
          ) : (
            <>
              <h2>
                {latest
                  ? `${latest.changes.length} ${latest.changes.length === 1 ? 'change' : 'changes'} in v${latest.version}`
                  : 'Changes'}
              </h2>
              {!latest && doc && <p className="muted">No changes in this version to review.</p>}
              {latest &&
                latest.changes.map((c) => (
                  <ChangeCard
                    key={keyOf(c)}
                    change={c}
                    author={latest.author}
                    authorType={latest.authorType}
                    reason={latest.reason}
                    createdAt={latest.createdAt}
                    kept={kept.has(keyOf(c))}
                    busy={busy}
                    onKeep={() => toggleKeep(c)}
                    onEdit={() => editChange(c)}
                    onUndo={() => undoChange(c, latest)}
                    onHover={(on) => setActiveChange(on ? c.index : null)}
                  />
                ))}
            </>
          )}
        </aside>
      </main>
    </>
  );
}
