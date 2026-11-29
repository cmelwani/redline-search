import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import { codePoints } from '../text';
import type { DocumentNavState, SearchHit, SearchResult } from '../types';
import ErrorBanner from './ErrorBanner';

const PAGE_SIZE = 20;

type Scope = 'doc' | 'all';

/**
 * Search box plus results panel. On a contract page it can search just that
 * contract or all of them; on the queue it always searches all.
 */
export default function Search({ documentId }: { documentId?: string }) {
  const navigate = useNavigate();
  const [q, setQ] = useState('');
  const [scope, setScope] = useState<Scope>('doc');
  // What the shown results were searched for, so "Show more" asks the same question.
  const [asked, setAsked] = useState<{ q: string; documentId?: string } | null>(null);
  const [result, setResult] = useState<SearchResult | null>(null);
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);

  async function run(question: { q: string; documentId?: string }, offset: number) {
    setLoading(true);
    setError(null);
    setOpen(true);
    try {
      const [page, docs] = await Promise.all([
        api.search({ ...question, limit: PAGE_SIZE, offset }),
        offset === 0 ? api.listDocuments() : Promise.resolve(null),
      ]);
      if (docs) setTitles(Object.fromEntries(docs.map((d) => [d.id, d.title])));
      setResult((prev) =>
        offset > 0 && prev ? { ...page, hits: [...prev.hits, ...page.hits] } : page,
      );
      setAsked(question);
    } catch (e) {
      setError(e);
    } finally {
      setLoading(false);
    }
  }

  function openHit(hit: SearchHit, edit: boolean) {
    setOpen(false);
    const state: DocumentNavState = {
      focus: {
        start: hit.start,
        end: hit.end,
        version: hit.version,
        matchedText: hit.matchedText,
        edit,
      },
    };
    navigate(`/documents/${encodeURIComponent(hit.documentId)}`, { state });
  }

  const groups = groupByDocument(result?.hits ?? []);

  return (
    <div className="search" onKeyDown={(e) => e.key === 'Escape' && setOpen(false)}>
      <form
        className="search-form"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          const text = q.trim();
          if (!text) return;
          void run({ q: text, documentId: documentId && scope === 'doc' ? documentId : undefined }, 0);
        }}
      >
        <input
          type="search"
          placeholder={documentId && scope === 'doc' ? 'Search this contract' : 'Search all contracts'}
          value={q}
          maxLength={1000}
          onChange={(e) => setQ(e.target.value)}
          onFocus={() => result && setOpen(true)}
        />
        {documentId && (
          <div className="segmented" role="group" aria-label="Search scope">
            <button type="button" aria-pressed={scope === 'doc'} onClick={() => setScope('doc')}>
              This contract
            </button>
            <button type="button" aria-pressed={scope === 'all'} onClick={() => setScope('all')}>
              All contracts
            </button>
          </div>
        )}
      </form>

      {open && (
        <div className="search-panel">
          <div className="search-panel-head">
            <span>
              {loading && !result
                ? 'Searching…'
                : result
                  ? `${result.total} ${result.total === 1 ? 'match' : 'matches'} for “${result.query}”`
                  : ''}
            </span>
            <button type="button" className="link" onClick={() => setOpen(false)}>
              Close
            </button>
          </div>
          {error !== null && <ErrorBanner error={error} />}
          {result && result.total === 0 && <p className="muted">No matches.</p>}
          {groups.map((g) => (
            <section key={g.documentId} className="search-group">
              <h3>
                {titles[g.documentId] ?? g.documentId}
                <span className="muted">
                  {' '}
                  · {g.hits.length} shown
                </span>
              </h3>
              <ul>
                {g.hits.map((hit) => (
                  <li key={`${hit.start}-${hit.end}`} className="hit">
                    <button type="button" className="hit-snippet" onClick={() => openHit(hit, false)}>
                      <Snippet hit={hit} />
                    </button>
                    <button
                      type="button"
                      className="small"
                      title="Open the contract with this match selected, ready to type a suggestion"
                      onClick={() => openHit(hit, true)}
                    >
                      Suggest here
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ))}
          {result && asked && result.hits.length < result.total && (
            <button
              type="button"
              className="show-more"
              disabled={loading}
              onClick={() => void run(asked, result.hits.length)}
            >
              {loading ? 'Loading…' : `Show more (${result.total - result.hits.length} left)`}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

/** The snippet with the match marked. start/end/snippetStart are code points. */
function Snippet({ hit }: { hit: SearchHit }) {
  const chars = codePoints(hit.snippet);
  const a = Math.max(0, hit.start - hit.snippetStart);
  const b = Math.max(a, hit.end - hit.snippetStart);
  return (
    <>
      {hit.snippetStart > 0 && '…'}
      {chars.slice(0, a).join('')}
      <mark>{chars.slice(a, b).join('')}</mark>
      {chars.slice(b).join('')}
    </>
  );
}

function groupByDocument(hits: SearchHit[]) {
  const groups: { documentId: string; hits: SearchHit[] }[] = [];
  for (const hit of hits) {
    let group = groups.find((g) => g.documentId === hit.documentId);
    if (!group) {
      group = { documentId: hit.documentId, hits: [] };
      groups.push(group);
    }
    group.hits.push(hit);
  }
  return groups;
}
