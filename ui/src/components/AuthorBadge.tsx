import type { AuthorType } from '../types';

/**
 * Who made a change: an "Agent" (light blue) or "Human" (sand) badge, then the
 * author's name if there is one.
 */
export default function AuthorBadge({ type, name }: { type: AuthorType; name: string | null }) {
  return (
    <span className="author">
      <span className={`author-badge ${type}`}>{type === 'agent' ? 'Agent' : 'Human'}</span>
      {name && <span className="author-name">{name}</span>}
    </span>
  );
}
