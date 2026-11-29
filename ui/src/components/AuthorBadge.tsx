import { REVIEWER_NAME } from '../reviewer';
import type { AuthorType } from '../types';

/**
 * Who made a change, the way a shared document shows it: a round avatar with
 * initials in the author's colour (agent blue, people green), then a name.
 */
export default function AuthorBadge({ type, name }: { type: AuthorType; name: string | null }) {
  const shown = displayName(type, name);
  return (
    <span className="author">
      <span className={`avatar ${type}`} aria-hidden="true">
        {initials(shown)}
      </span>
      <span className="author-name">{shown}</span>
    </span>
  );
}

/** "redline-agent" -> "Redline agent"; this UI's own reviewer -> "You". */
export function displayName(type: AuthorType, name: string | null): string {
  if (name === REVIEWER_NAME) return 'You';
  if (!name) return type === 'agent' ? 'Redline agent' : 'Someone';
  const words = name.replace(/[-_]+/g, ' ').trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function initials(shown: string): string {
  return shown
    .split(/\s+/)
    .slice(0, 2)
    .map((w) => w.charAt(0).toUpperCase())
    .join('');
}
