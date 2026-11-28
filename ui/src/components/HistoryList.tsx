import type { HistoryEntry } from '../types';
import { fullTime, timeAgo } from '../time';
import AuthorBadge from './AuthorBadge';
import { ChangeDiff } from './ChangeCard';

/** Every version, newest first. History is append-only: undo adds a version. */
export default function HistoryList({ versions }: { versions: HistoryEntry[] }) {
  return (
    <section className="history">
      <h2>History</h2>
      <ol>
        {[...versions].reverse().map((v) => (
          <li key={v.version} className={v.authorType}>
            <div className="history-head">
              <strong>v{v.version}</strong>
              <AuthorBadge type={v.authorType} name={v.author} />
              <time className="muted" title={fullTime(v.createdAt)}>
                {timeAgo(v.createdAt)}
              </time>
            </div>
            {v.reason && <div className="reason">{v.reason}</div>}
            {v.changes.map((c) => (
              <ChangeDiff key={c.index} oldText={c.oldText} newText={c.newText} />
            ))}
          </li>
        ))}
      </ol>
    </section>
  );
}
