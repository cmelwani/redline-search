// Typed client for the Redline API. Plain fetch, same origin (Vite proxies in dev).
import type {
  AcceptResult,
  ApiErrorBody,
  AskResult,
  Doc,
  DocSummary,
  History,
  SearchResult,
  Suggestion,
  SuggestionList,
  SuggestionRequest,
  SuggestionStatus,
} from './types';

/** An error response from the API, or NETWORK_ERROR if the server was unreachable. */
export class ApiError extends Error {
  readonly status: number;
  readonly errorCode: string;
  readonly details?: Record<string, unknown>;

  constructor(
    message: string,
    status: number,
    errorCode: string,
    details?: Record<string, unknown>,
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.errorCode = errorCode;
    this.details = details;
  }
}

async function request<T>(method: 'GET' | 'POST' | 'PATCH', path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError('Could not reach the Redline API. Is the server running?', 0, 'NETWORK_ERROR');
  }
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const err = (data ?? {}) as Partial<ApiErrorBody>;
    throw new ApiError(
      err.error ?? `Request failed (HTTP ${res.status})`,
      res.status,
      err.errorCode ?? 'HTTP_ERROR',
      err.details,
    );
  }
  return data as T;
}

const docPath = (id: string) => `/documents/${encodeURIComponent(id)}`;
const sugPath = (id: string, suggestionId: string) =>
  `${docPath(id)}/suggestions/${encodeURIComponent(suggestionId)}`;

export const api = {
  listDocuments: () => request<DocSummary[]>('GET', '/documents'),
  getDocument: (id: string) => request<Doc>('GET', docPath(id)),
  createDocument: (text: string) => request<Doc>('POST', '/documents', { text }),
  getHistory: (id: string) => request<History>('GET', `${docPath(id)}/changes`),

  // Suggestions: nothing changes in the document until one is accepted.
  listSuggestions: (id: string, status: SuggestionStatus | 'all' = 'pending') =>
    request<SuggestionList>('GET', `${docPath(id)}/suggestions?status=${status}`),
  createSuggestions: (id: string, body: SuggestionRequest) =>
    request<SuggestionList>('POST', `${docPath(id)}/suggestions`, body),
  updateSuggestionNote: (id: string, suggestionId: string, note: string | null) =>
    request<Suggestion>('PATCH', `${sugPath(id, suggestionId)}`, { note }),
  acceptSuggestion: (id: string, suggestionId: string, reviewer: string) =>
    request<AcceptResult>('POST', `${sugPath(id, suggestionId)}/accept`, { reviewer }),
  rejectSuggestion: (id: string, suggestionId: string, reviewer: string) =>
    request<Suggestion>('POST', `${sugPath(id, suggestionId)}/reject`, { reviewer }),

  /** Ask a question about one contract; the answer quotes its clauses. */
  ask: (id: string, question: string) => request<AskResult>('POST', `${docPath(id)}/ask`, { question }),

  /** Search one contract (documentId) or all of them. */
  search: (opts: { q: string; documentId?: string; limit?: number; offset?: number }) => {
    const params = new URLSearchParams({
      q: opts.q,
      limit: String(opts.limit ?? 20),
      offset: String(opts.offset ?? 0),
    });
    const base = opts.documentId ? `${docPath(opts.documentId)}/search` : '/search';
    return request<SearchResult>('GET', `${base}?${params}`);
  },
};
