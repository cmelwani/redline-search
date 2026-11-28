import type { AppliedChange, AuthorType } from '../types';
import { fullTime, timeAgo } from '../time';
import AuthorBadge from './AuthorBadge';

interface Props {
  change: AppliedChange;
  author: string | null;
  authorType: AuthorType;
  reason: string | null;
  createdAt: string;
  kept: boolean;
  busy: boolean;
  onKeep: () => void;
  onEdit: () => void;
  onUndo: () => void;
  onHover: (hovering: boolean) => void;
}

/** One change of the latest batch, in the right margin. */
export default function ChangeCard(props: Props) {
  const { change, author, authorType, reason, createdAt, kept, busy } = props;
  return (
    <article
      className={`change-card ${authorType}${kept ? ' kept' : ''}`}
      onMouseEnter={() => props.onHover(true)}
      onMouseLeave={() => props.onHover(false)}
    >
      <header>
        <AuthorBadge type={authorType} name={author} />
        <time title={fullTime(createdAt)}>{timeAgo(createdAt)}</time>
      </header>
      {reason && !kept && <p className="reason">{reason}</p>}
      <ChangeDiff oldText={change.oldText} newText={change.newText} />
      <div className="actions">
        <button
          type="button"
          className="small"
          onClick={props.onKeep}
          title="Acknowledge this change. Nothing is sent to the server."
        >
          {kept ? 'Kept ✓' : 'Keep'}
        </button>
        {!kept && (
          <>
            <button type="button" className="small" disabled={busy} onClick={props.onEdit}>
              Edit
            </button>
            <button
              type="button"
              className="small"
              disabled={busy}
              onClick={props.onUndo}
              title="Restores the old text as a NEW version. History is append-only, so this change stays on record."
            >
              Undo
            </button>
          </>
        )}
      </div>
    </article>
  );
}

/** "old → new", with placeholders for pure insertions and deletions. */
export function ChangeDiff({ oldText, newText }: { oldText: string; newText: string }) {
  return (
    <p className="diff">
      {oldText ? <del>{visible(oldText)}</del> : <span className="muted">(nothing)</span>}
      <span className="arrow"> → </span>
      {newText ? <ins>{visible(newText)}</ins> : <span className="muted">(deleted)</span>}
    </p>
  );
}

/** Whitespace-only text (common when editing the whole document) gets a label, or it is invisible. */
function visible(text: string): string {
  if (text.trim() !== '') return text;
  return text.includes('\n') ? '(line break)' : '(space)';
}
