import { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../api';
import AuthorBadge from '../components/AuthorBadge';
import ErrorBanner from '../components/ErrorBanner';
import Header from '../components/Header';
import NewDocumentForm from '../components/NewDocumentForm';
import { fullTime, timeAgo } from '../time';
import type { DocSummary } from '../types';

type Filter = 'review' | 'all';

/**
 * Home: the contracts and what waits on them.
 * "Needs review" = the agent has pending suggestions on it. The agent can only
 * suggest, so this is everything it has done that a person has not decided
 * yet; accepting or rejecting the last one takes the contract off the list.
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

  const rows = docs ?? [];
  const needsReview = rows.filter((doc) => doc.pendingSuggestions.agent > 0);
  const shown = filter === 'review' ? needsReview : rows;

  return (
    <>
      <Header />
      <main className="page">
        <div className="toolbar">
          <h1>Contracts</h1>
          <span className="spacer" />
          <button type="button" className="ghost" onClick={load}>
            Refresh
          </button>
          <button type="button" className="primary" onClick={() => setCreating(true)}>
            New contract
          </button>
        </div>

        <div className="tabs" role="tablist" aria-label="Filter">
          <button type="button" role="tab" aria-selected={filter === 'review'} onClick={() => setFilter('review')}>
            Needs review <span className="count">{needsReview.length}</span>
          </button>
          <button type="button" role="tab" aria-selected={filter === 'all'} onClick={() => setFilter('all')}>
            All <span className="count">{rows.length}</span>
          </button>
        </div>

        {creating && <NewDocumentForm onCancel={() => setCreating(false)} />}
        {error !== null && <ErrorBanner error={error} onDismiss={() => setError(null)} />}

        {docs === null && error === null && <p className="muted">Loading…</p>}

        {docs !== null && docs.length === 0 && (
          <div className="empty">
            <h2>Add your first contract</h2>
            <p>
              Paste one with <strong>New contract</strong>, or load the samples by running{' '}
              <code>./samples/seed.sh</code> while the API is running.
            </p>
          </div>
        )}

        {docs !== null && docs.length > 0 && shown.length === 0 && (
          <div className="empty">
            <h2>All caught up</h2>
            <p>No agent suggestions are waiting for a decision.</p>
            <button type="button" onClick={() => setFilter('all')}>
              Show all contracts
            </button>
          </div>
        )}

        {shown.length > 0 && (
          <table className="queue">
            <thead>
              <tr>
                <th>Contract</th>
                <th className="num">To review</th>
                <th>Last change</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((doc) => (
                <QueueRow key={doc.id} doc={doc} />
              ))}
            </tbody>
          </table>
        )}
      </main>
    </>
  );
}

/** One contract. The whole row opens it; the title is the real link (keyboard, screen readers). */
function QueueRow({ doc }: { doc: DocSummary }) {
  const navigate = useNavigate();
  const href = `/documents/${encodeURIComponent(doc.id)}`;
  const { total, agent } = doc.pendingSuggestions;
  return (
    <tr onClick={() => navigate(href)}>
      <td className="queue-title">
        <Link to={href} onClick={(e) => e.stopPropagation()}>
          {doc.title}
        </Link>
      </td>
      <td className="num">
        {total > 0 ? (
          <span title={`${agent} from the agent, ${total - agent} from people`}>{total}</span>
        ) : (
          <span className="muted">—</span>
        )}
      </td>
      <td className="queue-meta">
        {doc.lastChange ? (
          <>
            <AuthorBadge type={doc.lastChange.authorType} name={doc.lastChange.author} />
            <time className="muted" title={fullTime(doc.lastChange.createdAt)}>
              {timeAgo(doc.lastChange.createdAt)}
            </time>
          </>
        ) : (
          <time className="muted" title={fullTime(doc.createdAt)}>
            Added {timeAgo(doc.createdAt)}
          </time>
        )}
      </td>
    </tr>
  );
}
