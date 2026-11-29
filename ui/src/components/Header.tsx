import { Link } from 'react-router-dom';
import Search from './Search';

/**
 * Top bar on both screens: product name, where you are (Contracts / title on a
 * contract page), and search.
 */
export default function Header({ documentId, title }: { documentId?: string; title?: string }) {
  return (
    <header className="app-header">
      <nav className="crumbs" aria-label="Breadcrumb">
        <Link to="/" className="brand">
          Redline
        </Link>
        {documentId && (
          <>
            <span className="crumb-sep" aria-hidden="true">
              /
            </span>
            <Link to="/" className="crumb">
              Contracts
            </Link>
            <span className="crumb-sep" aria-hidden="true">
              /
            </span>
            <h1 className="crumb-current" title={title}>
              {title ?? ''}
            </h1>
          </>
        )}
      </nav>
      <Search documentId={documentId} />
    </header>
  );
}
