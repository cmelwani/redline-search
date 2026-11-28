import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api } from '../api';
import ErrorBanner from './ErrorBanner';

/** Paste a contract, POST /documents, then open it. */
export default function NewDocumentForm({ onCancel }: { onCancel: () => void }) {
  const navigate = useNavigate();
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function create() {
    setBusy(true);
    setError(null);
    try {
      const doc = await api.createDocument(text);
      navigate(`/documents/${encodeURIComponent(doc.id)}`);
    } catch (e) {
      setError(e);
      setBusy(false);
    }
  }

  return (
    <form
      className="card new-doc"
      onSubmit={(e) => {
        e.preventDefault();
        if (text.trim()) void create();
      }}
    >
      <label>
        Paste the contract text
        <textarea
          autoFocus
          rows={12}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={'MASTER SERVICES AGREEMENT\n\nThis Agreement is entered into…'}
        />
      </label>
      {error !== null && <ErrorBanner error={error} />}
      <div className="actions">
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="primary" disabled={busy || !text.trim()}>
          {busy ? 'Creating…' : 'Create and open'}
        </button>
      </div>
    </form>
  );
}
