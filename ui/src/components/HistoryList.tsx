import type { HistoryEntry } from '../types';
import { fullTime, timeAgo } from '../time';
import AuthorBadge from './AuthorBadge';
import { ChangeText } from './SuggestionCards';

/**
 * The audit trail: every version, newest first, with who made it (agent or
 * person), why, and what changed. Collapsed by default to keep the page simple.
 */
export default function HistoryList({ versions }: { versions: HistoryEntry[] }) {
  return (
    <details className="history">
      <summary>
        Version history <span className="muted">· {versions.length}</span>
      </summary>
      <ol>
        {[...versions].reverse().map((v) => (
          <li key={v.version}>
            <div className="history-head">
              <AuthorBadge type={v.authorType} name={v.author} />
              <span className="muted">Version {v.version}</span>
              <time className="muted" title={fullTime(v.createdAt)}>
                {timeAgo(v.createdAt)}
              </time>
            </div>
            {v.reason && <div className="reason">{v.reason}</div>}
            {v.changes.map((c) => (
              <ChangeText key={c.index} oldText={c.oldText} newText={c.newText} tense="past" />
            ))}
          </li>
        ))}
      </ol>
    </details>
  );
}
