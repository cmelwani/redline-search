import { BrowserRouter, Link, Route, Routes, useParams } from 'react-router-dom';
import ReviewQueue from './screens/ReviewQueue';
import DocumentView from './screens/DocumentView';

// Vite's base is "/ui/"; the router wants it without the trailing slash.
const BASENAME = import.meta.env.BASE_URL.replace(/\/$/, '');

export default function App() {
  return (
    <BrowserRouter basename={BASENAME}>
      <Routes>
        <Route path="/" element={<ReviewQueue />} />
        <Route path="/documents/:id" element={<DocumentRoute />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </BrowserRouter>
  );
}

// key={id}: moving from one contract to another starts with fresh state
// (no leftover draft, selected card or scroll target from the previous one).
function DocumentRoute() {
  const { id = '' } = useParams();
  return <DocumentView key={id} id={id} />;
}

function NotFound() {
  return (
    <main className="page narrow">
      <h1>Page not found</h1>
      <p>
        <Link to="/">Back to the review queue</Link>
      </p>
    </main>
  );
}
