import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const API = 'http://localhost:8000';

export default defineConfig({
  // The app lives under /ui/ both in dev (http://localhost:5173/ui/) and when
  // FastAPI serves the build (http://localhost:8000/ui/). Keeping it under /ui/
  // in dev too means a page route like /ui/documents/doc_1 never collides
  // with the proxied API route /documents/doc_1.
  base: '/ui/',
  plugins: [react()],
  server: {
    proxy: {
      '/documents': API,
      '/search': API,
      '/health': API,
    },
  },
});
