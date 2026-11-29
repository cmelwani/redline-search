import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { api, ApiError } from '../api';
import AskPanel from '../components/AskPanel';
import ErrorBanner, { errorMessage } from '../components/ErrorBanner';
import Header from '../components/Header';
import HistoryList from '../components/HistoryList';
import { DraftCard, PendingCard } from '../components/SuggestionCards';
import SuggestSurface, { scrollToChange } from '../components/SuggestSurface';
import { useCardLayout } from '../cardLayout';
import type { PendingMark } from '../overlay';
import { REVIEWER_NAME } from '../reviewer';
import { baseToDisplay, hasChanges } from '../suggestModel';
import { cpSlice, type Range } from '../text';
import { timeAgo } from '../time';
import type { Doc, DocumentNavState, HistoryEntry, Suggestion } from '../types';
import { useSuggestDraft } from '../useSuggestDraft';

/** The API accepts at most this many suggestions in one request. */
const MAX_SUGGESTIONS_PER_SUBMIT = 500;

/**
 * One contract, always open for suggesting (like a shared document in
 * Suggesting mode): click anywhere and type, and the change shows as a draft
 * suggestion. Submit sends the drafts for review; nothing changes until a
 * suggestion is accepted. Pending suggestions are drawn inline in the same
 * text, each with a card: Accept or Reject. The History section below is the
 * audit trail.
 */
export default function DocumentView({ id }: { id: string }) {
  const location = useLocation();
  const [doc, setDoc] = useState<Doc | null>(null);
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  const [pending, setPending] = useState<Suggestion[]>([]);
  const [outdated, setOutdated] = useState<Suggestion[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [flash, setFlash] = useState<Range | null>(null);
  const [busy, setBusy] = useState(false);
  const [activeSuggestion, setActiveSuggestion] = useState<string | null>(null);

  // The version the draft is on: every draft position refers to its text. It
  // only moves to a newer version when there are no drafts to lose.
  const [base, setBase] = useState<Doc | null>(null);
  const { state: draftState, dispatch, drafts } = useSuggestDraft();
  const [activeDraft, setActiveDraft] = useState<number | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [suggestError, setSuggestError] = useState<unknown>(null);
  const [focusTick, setFocusTick] = useState(0);
  const surfaceRef = useRef<HTMLDivElement>(null);
  const marginRef = useRef<HTMLElement>(null);
  const dirty = hasChanges(draftState.segs);
  const current = useRef({ base, segs: draftState.segs });
  current.current = { base, segs: draftState.segs };

  const load = useCallback(async () => {
    const [d, h, p, o] = await Promise.all([
      api.getDocument(id),
      api.getHistory(id),
      api.listSuggestions(id, 'pending'),
      api.listSuggestions(id, 'outdated'),
    ]);
    setDoc(d);
    setHistory(h.versions);
    setPending(p.suggestions);
    setOutdated(o.suggestions);
    return d;
  }, [id]);

  /**
   * Suggest on `d`: start a fresh draft on it, unless there are drafts to keep
   * (and `reset` is not set). `select` (base code points) puts the caret there.
   */
  const adopt = useCallback(
    (d: Doc, opts: { reset?: boolean; select?: Range } = {}) => {
      const { base: b, segs } = current.current;
      const keep = !opts.reset && b !== null && hasChanges(segs);
      const sel = opts.select;
      if (!keep) {
        setBase(d);
        setActiveDraft(null);
        setSuggestError(null);
        const at = (cp: number) => cpSlice(d.text, 0, cp).length; // all text is "keep" at first
        dispatch({ type: 'reset', base: d.text, selection: sel ? { from: at(sel.start), to: at(sel.end) } : undefined });
      } else if (sel && b.version === d.version) {
        dispatch({ type: 'redraw', selection: { from: baseToDisplay(segs, sel.start), to: baseToDisplay(segs, sel.end) } });
      }
      if (sel) setFocusTick((t) => t + 1);
    },
    [dispatch],
  );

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
        if (cancelled) return;
        // The hit came from an older version: only trust it if the text is still there.
        const stale =
          focus && focus.version !== d.version && cpSlice(d.text, focus.start, focus.end) !== focus.matchedText;
        if (stale) setError(new Error('This contract changed after you searched, so that match may have moved. Search again.'));
        const hit = focus && !stale ? { start: focus.start, end: focus.end } : undefined;
        adopt(d, { select: hit && focus?.edit ? hit : undefined }); // "Suggest here": the hit selected
        if (hit) setFlash(hit);
      },
      (e) => !cancelled && setError(e),
    );
    return () => {
      cancelled = true;
    };
  }, [load, adopt, location.key, location.state]);

  // After a flash range renders: scroll to it, then fade.
  useEffect(() => {
    if (!flash) return;
    document.querySelector('.paper .flash')?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    const timer = window.setTimeout(() => setFlash(null), 2500);
    return () => window.clearTimeout(timer);
  }, [flash]);

  // ⌘/Ctrl+S submits the drafts.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
        e.preventDefault();
        void submitSuggestions();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  // Closing or reloading the tab with unsubmitted suggestions asks first.
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  // Pending suggestions refer to the current version: draw them only while the draft is on it.
  const onCurrent = base !== null && doc !== null && base.version === doc.version;
  const marks = useMemo<PendingMark[]>(
    () =>
      onCurrent
        ? pending.map((s) => ({ id: s.id, start: s.start, end: s.end, replacement: s.replacement, authorType: s.authorType }))
        : [],
    [pending, onCurrent],
  );
  const problems = useMemo(() => {
    const out = new Map<number, string>();
    for (const d of drafts) {
      if (marks.some((m) => overlaps(d, m))) {
        out.set(d.id, 'This overlaps a pending suggestion. Accept or reject that one first.');
      }
    }
    return out;
  }, [drafts, marks]);

  // ---------- Selecting: inline text <-> cards ----------

  function selectSuggestion(sid: string, from: 'text' | 'card') {
    setActiveSuggestion(sid);
    setActiveDraft(null);
    // Cards sit beside their text, so selecting from the text needs no scrolling.
    if (from === 'card') scrollToChange(surfaceRef.current, { sug: sid });
  }

  function selectDraft(draftId: number, from: 'text' | 'card') {
    setActiveDraft(draftId);
    setActiveSuggestion(null);
    if (from === 'card') scrollToChange(surfaceRef.current, { draft: draftId });
  }

  // Place the cards beside their changes; again whenever the text or the cards change.
  const activeCard = activeDraft !== null ? `draft-${activeDraft}` : activeSuggestion;
  useCardLayout(surfaceRef, marginRef, activeCard, [draftState.tick, pending, drafts.length, problems]);

  function onCaret(draftId: number | null, sid: string | null) {
    if (draftId !== null) {
      if (draftId !== activeDraft) selectDraft(draftId, 'text');
    } else if (sid !== null) {
      if (sid !== activeSuggestion) selectSuggestion(sid, 'text');
    } else {
      setActiveDraft(null);
      setActiveSuggestion(null);
    }
  }

  // ---------- Pending suggestions ----------

  async function resolve(s: Suggestion, action: 'accept' | 'reject') {
    if (!doc) return;
    // Accepting changes the text, so drafts made on the old text cannot be kept.
    if (
      action === 'accept' &&
      drafts.length > 0 &&
      !window.confirm(
        `Accepting changes the contract, so your ${drafts.length} unsaved ${
          drafts.length === 1 ? 'suggestion' : 'suggestions'
        } will be discarded. Accept anyway?`,
      )
    )
      return;
    setBusy(true);
    setError(null);
    try {
      if (action === 'accept') await api.acceptSuggestion(doc.id, s.id, REVIEWER_NAME);
      else await api.rejectSuggestion(doc.id, s.id, REVIEWER_NAME);
      adopt(await load(), { reset: action === 'accept' });
    } catch (e) {
      setError(e);
      await load().then(adopt, () => undefined); // e.g. it went outdated meanwhile: show that
    } finally {
      setBusy(false);
    }
  }

  async function saveNote(s: Suggestion, note: string) {
    if (!doc) return;
    const updated = await api.updateSuggestionNote(doc.id, s.id, note || null);
    const swap = (list: Suggestion[]) => list.map((x) => (x.id === updated.id ? updated : x));
    setPending(swap);
    setOutdated(swap);
  }

  // ---------- Drafts ----------

  async function submitSuggestions() {
    if (!base || submitting || drafts.length === 0) return;
    if (problems.size > 0) {
      setSuggestError(new Error('Some suggestions overlap pending ones (see the cards). Change them, then submit.'));
      return;
    }
    if (drafts.length > MAX_SUGGESTIONS_PER_SUBMIT) {
      setSuggestError(new Error(`One submit can hold at most ${MAX_SUGGESTIONS_PER_SUBMIT} suggestions.`));
      return;
    }
    setSubmitting(true);
    setSuggestError(null);
    try {
      await api.createSuggestions(base.id, {
        baseVersion: base.version,
        author: REVIEWER_NAME,
        authorType: 'human',
        suggestions: drafts.map((d) => ({
          start: d.start,
          end: d.end,
          replacement: d.replacement,
          note: d.note.trim() || undefined,
        })),
      });
    } catch (e) {
      setSuggestError(e); // the draft stays
      setSubmitting(false);
      return;
    }
    try {
      adopt(await load(), { reset: true });
    } catch (e) {
      setError(e);
    } finally {
      setSubmitting(false);
    }
  }

  function discardSuggestions() {
    if (!window.confirm('Discard your suggestions? They have not been submitted.')) return;
    const d = doc ?? base;
    if (d) adopt(d, { reset: true });
  }

  const reload = () => {
    setError(null);
    load().then(adopt, setError);
  };

  /** After a version conflict: drop the drafts and suggest on the latest version. */
  function loadLatest() {
    if (!window.confirm('Load the latest copy of the contract? Your unsubmitted suggestions will be discarded.')) return;
    setError(null);
    load().then((d) => adopt(d, { reset: true }), setError);
  }

  // ---------- Render ----------

  return (
    <>
      <Header documentId={id} title={doc?.title} />
      <main className="doc-layout">
        <div className="doc-main">
          {doc && (
            <div className="doc-meta muted">
              Version {doc.version} · updated {timeAgo(doc.updatedAt)}
            </div>
          )}

          {error !== null && <ErrorBanner error={error} onReload={reload} onDismiss={() => setError(null)} />}

          <AskPanel documentId={id} shownVersion={base?.version ?? null} onShow={(range) => setFlash({ ...range })} />

          {base ? (
            <>
              <DraftBar
                count={drafts.length}
                submitting={submitting}
                error={suggestError}
                onSubmit={() => void submitSuggestions()}
                onDiscard={discardSuggestions}
                onReload={loadLatest}
                onDismissError={() => setSuggestError(null)}
              />
              <SuggestSurface
                state={draftState}
                dispatch={dispatch}
                rootRef={surfaceRef}
                pending={marks}
                flash={flash}
                activeDraft={activeDraft}
                activeSuggestion={activeSuggestion}
                focusTick={focusTick}
                onCaret={onCaret}
              />
            </>
          ) : (
            error === null && <p className="muted">Loading…</p>
          )}

          {outdated.length > 0 && (
            <details className="outdated-group">
              <summary>Outdated suggestions ({outdated.length})</summary>
              <p className="muted">
                The text these would change was edited after they were made, so they can't be applied as they are.
                Dismiss them, or make the change again in the contract.
              </p>
              {outdated.map((s) => (
                <PendingCard
                  key={s.id}
                  suggestion={s}
                  active={false}
                  busy={busy}
                  onActivate={() => undefined}
                  onSaveNote={(note) => saveNote(s, note)}
                  onReject={() => void resolve(s, 'reject')}
                />
              ))}
            </details>
          )}

          {history.length > 0 && <HistoryList versions={history} />}
        </div>

        {/* Every card beside its change (see cardLayout.ts), drafts and pending alike. */}
        <aside className="margin" ref={marginRef} aria-label="Suggestions">
          {pending.length > 0 && !onCurrent && base && (
            <p className="muted hint">
              These suggestions were made on a newer copy than your drafts, so they aren't shown in the text.
            </p>
          )}
          {drafts.map((d) => (
            <DraftCard
              key={`draft-${d.id}`}
              draft={d}
              active={d.id === activeDraft}
              problem={problems.get(d.id)}
              onActivate={() => selectDraft(d.id, 'card')}
              onNote={(text) => dispatch({ type: 'note', id: d.id, text })}
              onRemove={() => dispatch({ type: 'remove', id: d.id })}
            />
          ))}
          {pending.map((s) => (
            <PendingCard
              key={s.id}
              suggestion={s}
              active={s.id === activeSuggestion}
              busy={busy || submitting}
              onActivate={() => selectSuggestion(s.id, 'card')}
              onSaveNote={(note) => saveNote(s, note)}
              onAccept={() => void resolve(s, 'accept')}
              onReject={() => void resolve(s, 'reject')}
            />
          ))}
        </aside>
      </main>
    </>
  );
}

/** Same rule as the server: shared text, an insertion strictly inside, or two insertions at one point. */
function overlaps(a: Range, b: Range): boolean {
  return (a.start < b.end && b.start < a.end) || (a.start === a.end && a.start === b.start && b.start === b.end);
}

interface BarProps {
  count: number;
  submitting: boolean;
  error: unknown;
  onSubmit: () => void;
  onDiscard: () => void;
  onReload: () => void;
  onDismissError: () => void;
}

/**
 * The bar over the contract. Always there, so the text never jumps: it says
 * "Suggesting" (the page's only mode) until there are drafts, then
 * "N draft suggestions · Discard · Submit". Sticks under the header.
 */
function DraftBar({ count, submitting, error, onSubmit, onDiscard, onReload, onDismissError }: BarProps) {
  const conflict = error instanceof ApiError && error.errorCode === 'VERSION_CONFLICT';
  return (
    <div className={`draft-bar${count > 0 ? ' has-drafts' : ''}`} role="region" aria-label="Your suggestions">
      <div className="draft-bar-row">
        {count === 0 ? (
          <span className="mode" title="Everything you type becomes a suggestion; the contract changes only when one is accepted.">
            <span className="mode-dot" aria-hidden="true" /> Suggesting
          </span>
        ) : (
          <>
            <span className="draft-count">
              {submitting ? 'Submitting…' : `${count} draft ${count === 1 ? 'suggestion' : 'suggestions'}`}
            </span>
            <span className="spacer" />
            <button type="button" className="small ghost" onClick={onDiscard} disabled={submitting}>
              Discard
            </button>
            <button
              type="button"
              className="small primary"
              onClick={onSubmit}
              disabled={submitting}
              title="Send for review (⌘S). ⌘Z undoes typing."
            >
              Submit
            </button>
          </>
        )}
      </div>
      {error !== null && (
        <div className="banner" role="alert">
          <span>
            {conflict
              ? "This contract changed while you were suggesting. Nothing was submitted and your suggestions are still here. Load the latest copy, then make them again."
              : errorMessage(error)}
          </span>
          <span className="banner-actions">
            {conflict ? (
              <button type="button" className="primary small" onClick={onReload}>
                Load latest
              </button>
            ) : (
              <button type="button" className="link" onClick={onDismissError}>
                Dismiss
              </button>
            )}
          </span>
        </div>
      )}
    </div>
  );
}
