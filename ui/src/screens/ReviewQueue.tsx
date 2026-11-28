import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api';
import AuthorBadge from '../components/AuthorBadge';
import ErrorBanner from '../components/ErrorBanner';
import Header from '../components/Header';
import NewDocumentForm from '../components/NewDocumentForm';
import { getLastSeen } from '../seen';
import { fullTime, timeAgo } from '../time';
import type { DocSummary } from '../types';

type Filter = 'review' | 'all';

/**
 * Home: the contracts the agent has redlined since this reviewer last looked.
 * "Needs review" = the latest change was made by the agent, after the last
 * version opened in this browser. The reviewer's own edits never need review.
 */
export default function ReviewQueue() {
  const [docs, setDocs] = useState<DocSummary[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [filter, setFilter] = useState<Filter>('review');
  const [creating, setCreating] = useState(false);

  const load = useCallback(() => {
    setError(null);
    api.listDocuments().then(setDocs, setError);
  }, []);
  useEffect(load, [load]);

  const rows = (docs ?? []).map((doc) => {
    // A remembered version HIGHER than the current one means the server's
    // in-memory data was reset since this browser last looked, so it counts
    // as unseen too: compare with !==, not <.
    const lastSeen = getLastSeen(doc.id);
    const seen = lastSeen === doc.version;
    const agentChanged = doc.lastChange?.authorType === 'agent' && !seen;
    return { doc, lastSeen, agentChanged };
  });
  const needsReview = rows.filter((r) => r.agentChanged);
  const shown = filter === 'review' ? needsReview : rows;

  return (
    <>
      <Header />
      <main className="page">
        <div className="toolbar">
          <h1>Review queue</h1>
          <div className="segmented" role="group" aria-label="Filter">
            <button type="button" aria-pressed={filter === 'review'} onClick={() => setFilter('review')}>
              Needs review ({needsReview.length})
            </button>
            <button type="button" aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>
              All ({rows.length})
            </button>
          </div>
          <span className="spacer" />
          <button type="button" onClick={load}>
            Refresh
          </button>
          <button type="button" className="primary" onClick={() => setCreating(true)}>
            New document
          </button>
        </div>

        {creating && <NewDocumentForm onCancel={() => setCreating(false)} />}
        {error !== null && <ErrorBanner error={error} onDismiss={() => setError(null)} />}

        {docs === null && error === null && <p className="muted">Loading…</p>}

        {docs !== null && docs.length === 0 && (
          <div className="empty">
            <h2>No contracts yet</h2>
            <p>
              Create one with <strong>New document</strong>, or load the three sample contracts
              (with one agent redline) by running <code>./samples/seed.sh</code> from the project
              folder while the API is running.
            </p>
          </div>
        )}

        {docs !== null && docs.length > 0 && shown.length === 0 && (
          <div className="empty">
            <h2>All caught up</h2>
            <p>The agent has not changed anything since you last looked.</p>
            <button type="button" onClick={() => setFilter('all')}>
              Show all contracts
            </button>
          </div>
        )}

        <ul className="queue">
          {shown.map(({ doc, lastSeen, agentChanged }) => (
            <li key={doc.id}>
              <Link to={`/documents/${encodeURIComponent(doc.id)}`} className="queue-row">
                <div className="queue-main">
                  <div className="queue-title">
                    {doc.title}
                    <span className="muted"> · v{doc.version}</span>
                    <StatusBadge version={doc.version} lastSeen={lastSeen} agentChanged={agentChanged} />
                  </div>
                  {doc.lastChange?.reason && <div className="reason">{doc.lastChange.reason}</div>}
                </div>
                <div className="queue-meta">
                  {doc.lastChange ? (
                    <>
                      <div>
                        <AuthorBadge type={doc.lastChange.authorType} name={doc.lastChange.author} />
                      </div>
                      <time className="muted" title={fullTime(doc.lastChange.createdAt)}>
                        {timeAgo(doc.lastChange.createdAt)} · {doc.lastChange.changeCount}{' '}
                        {doc.lastChange.changeCount === 1 ? 'change' : 'changes'}
                      </time>
                    </>
                  ) : (
                    <time className="muted" title={fullTime(doc.createdAt)}>
                      Created {timeAgo(doc.createdAt)}
                    </time>
                  )}
                </div>
              </Link>
            </li>
          ))}
        </ul>
      </main>
    </>
  );
}

function StatusBadge(props: { version: number; lastSeen: number; agentChanged: boolean }) {
  const { version, lastSeen, agentChanged } = props;
  if (agentChanged) {
    return <span className="badge">Needs review{lastSeen > 0 && lastSeen < version && ` · since v${lastSeen}`}</span>;
  }
  if (lastSeen === 0) return <span className="badge quiet">Not opened</span>;
  if (version !== lastSeen) return <span className="badge quiet">Updated since you looked</span>;
  return <span className="badge quiet">Seen</span>;
}
