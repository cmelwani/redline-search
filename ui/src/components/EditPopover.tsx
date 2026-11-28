import { useState } from 'react';

export interface Anchor {
  top: number;
  left: number;
}

interface Props {
  anchor: Anchor; // position inside the document column
  original: string; // the current text in the range being replaced
  initial: string; // starting value of the replacement box
  busy: boolean;
  onApply: (replacement: string, reason: string) => void;
  onCancel: () => void;
}

/** Small form floating under the text being edited. */
export default function EditPopover({ anchor, original, initial, busy, onApply, onCancel }: Props) {
  const [replacement, setReplacement] = useState(initial);
  const [reason, setReason] = useState('');
  const unchanged = replacement === original;

  const apply = () => {
    if (!busy && !unchanged) onApply(replacement, reason.trim());
  };

  return (
    <form
      className="popover"
      style={{ top: anchor.top, left: anchor.left }}
      onSubmit={(e) => {
        e.preventDefault();
        apply();
      }}
      onKeyDown={(e) => {
        if (e.key === 'Escape') onCancel();
        if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
          e.preventDefault();
          apply();
        }
      }}
    >
      <div className="popover-label">Replace</div>
      <blockquote className="popover-original">{original || '(insert at this point)'}</blockquote>
      <label>
        With
        <textarea autoFocus rows={3} value={replacement} onChange={(e) => setReplacement(e.target.value)} />
      </label>
      <label>
        Reason <span className="muted">(optional)</span>
        <input value={reason} maxLength={2000} onChange={(e) => setReason(e.target.value)} />
      </label>
      <div className="actions">
        <span className="muted hint">⌘/Ctrl+Enter to apply</span>
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
        <button type="submit" className="primary" disabled={busy || unchanged}>
          {busy ? 'Applying…' : 'Apply'}
        </button>
      </div>
    </form>
  );
}
