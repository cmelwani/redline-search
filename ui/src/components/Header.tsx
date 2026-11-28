import { Link } from 'react-router-dom';
import Search from './Search';

/** Top bar on both screens: product name and search. */
export default function Header({ documentId }: { documentId?: string }) {
  return (
    <header className="app-header">
      <Link to="/" className="brand">
        Redline
      </Link>
      <Search documentId={documentId} />
    </header>
  );
}
