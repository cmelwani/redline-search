import { useState } from 'react';
import { api, ApiError } from '../api';
import type { Range } from '../text';
import type { AskResult } from '../types';
import ErrorBanner from './ErrorBanner';

const COVERAGE_LABEL: Record<AskResult['coverage'], string> = {
  answered: 'Answer',
  related: 'Not directly covered · related clauses',
  not_covered: 'Not covered',
};

interface Props {
  documentId: string;
  /** The version shown in the contract below; quotes can be shown only on the version answered. */
  shownVersion: number | null;
  /** Scroll to and highlight a range of the shown contract (code points). */
  onShow: (range: Range) => void;
}

/**
 * "Ask about this contract": a question in plain words, an answer drawn only
 * from the contract's own clauses, and the exact quotes it relied on. Click a
 * quote to see it in the contract. The server checks every quote against the
 * text, so a quote shown here is always really there.
 */
export default function AskPanel({ documentId, shownVersion, onShow }: Props) {
  const [question, setQuestion] = useState('');
  const [asking, setAsking] = useState(false);
  const [result, setResult] = useState<AskResult | null>(null);
  const [error, setError] = useState<unknown>(null);

  async function ask() {
    const q = question.trim();
    if (!q || asking) return;
    setAsking(true);
    setError(null);
    try {
      setResult(await api.ask(documentId, q));
    } catch (e) {
      setError(e);
    } finally {
      setAsking(false);
    }
  }

  const stale = result !== null && shownVersion !== null && result.version !== shownVersion;
  const unavailable = error instanceof ApiError && error.errorCode === 'RAG_UNAVAILABLE';

  return (
    <section className="ask" aria-label="Ask about this contract">
      <form
        className="ask-form"
        onSubmit={(e) => {
          e.preventDefault();
          void ask();
        }}
      >
        <input
          type="text"
          placeholder="Ask about this contract, e.g. “Can we terminate early?”"
          value={question}
          maxLength={1000}
          onChange={(e) => setQuestion(e.target.value)}
          aria-label="Question about this contract"
        />
        <button type="submit" className="small primary" disabled={asking || !question.trim()}>
          {asking ? 'Reading…' : 'Ask'}
        </button>
      </form>

      {asking && (
        <p className="muted ask-note">
          Reading the contract… The first question about a contract can take up to a minute.
        </p>
      )}

      {error !== null &&
        (unavailable ? (
          <p className="muted ask-note" role="status">
            Asking questions isn’t set up on this server yet: {(error as ApiError).message}
          </p>
        ) : (
          <ErrorBanner error={error} onDismiss={() => setError(null)} />
        ))}

      {result && !asking && (
        <div className={`ask-answer${result.found ? '' : ' not-found'}`} aria-live="polite">
          <p className="ask-label">{COVERAGE_LABEL[result.coverage]}</p>
          <p className="ask-text">{result.answer}</p>

          {result.citations.length > 0 && (
            <ol className="ask-citations" aria-label="Quoted from the contract">
              {result.citations.map((c) => (
                <li key={`${c.start}-${c.end}`}>
                  <button
                    type="button"
                    className="ask-quote"
                    disabled={stale}
                    title={stale ? 'The contract changed after this answer. Ask again.' : 'Show in the contract'}
                    onClick={() => onShow({ start: c.start, end: c.end })}
                  >
                    “{c.quote.split(/\s+/).join(' ')}”
                  </button>
                  {c.heading && <span className="muted ask-heading">{c.heading}</span>}
                </li>
              ))}
            </ol>
          )}

          {stale && (
            <p className="muted ask-note">
              The contract changed after this answer, so the quotes may have moved. Ask again to see them.
            </p>
          )}
          <p className="muted ask-note">
            Answered from this contract’s text only. Check the quoted clauses; this isn’t legal advice.
          </p>
        </div>
      )}
    </section>
  );
}
