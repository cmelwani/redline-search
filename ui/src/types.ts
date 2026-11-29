// Shapes of the Redline API's JSON (camelCase), mirroring app/models.py.
// Every start/end is a position in Unicode code points (see text.ts).

export interface Doc {
  id: string;
  version: number;
  title: string; // display title, computed by the server
  text: string;
  createdAt: string;
  updatedAt: string;
}

export interface AppliedChange {
  index: number;
  start: number; // in the previous version's text
  end: number;
  newStart: number; // in this version's text
  newEnd: number;
  oldText: string;
  newText: string;
}

/** Who made a version: the redlining agent (API) or a person (this UI). */
export type AuthorType = 'agent' | 'human';

export interface HistoryEntry {
  version: number;
  createdAt: string;
  author: string | null;
  authorType: AuthorType; // "human" for version 1 ("Created")
  reason: string | null;
  changes: AppliedChange[]; // empty for version 1 ("Created")
}

export interface History {
  id: string;
  versions: HistoryEntry[];
}

export interface LastChange {
  version: number;
  author: string | null;
  authorType: AuthorType;
  reason: string | null;
  createdAt: string;
  changeCount: number;
}

export interface DocSummary {
  id: string;
  version: number;
  title: string;
  length: number;
  createdAt: string;
  updatedAt: string;
  lastChange: LastChange | null; // null while at version 1
  pendingSuggestions: { total: number; agent: number };
}

// ---------- Suggestions: proposed changes that wait for approval ----------

export type SuggestionStatus = 'pending' | 'accepted' | 'rejected' | 'outdated';

export interface Suggestion {
  id: string;
  documentId: string;
  start: number; // code points in the CURRENT version while pending
  end: number;
  oldText: string;
  replacement: string;
  note: string | null;
  author: string | null;
  authorType: AuthorType;
  status: SuggestionStatus;
  baseVersion: number;
  createdAt: string;
  resolvedAt: string | null;
  resolvedBy: string | null;
}

export interface SuggestionRequest {
  baseVersion: number;
  author?: string;
  authorType?: AuthorType;
  suggestions: { start: number; end: number; replacement: string; note?: string }[];
}

export interface SuggestionList {
  suggestions: Suggestion[];
}

export interface AcceptResult {
  document: Doc;
  suggestion: Suggestion;
}

export interface SearchHit {
  documentId: string;
  version: number;
  matchedText: string;
  start: number;
  end: number;
  occurrence: number | null;
  snippet: string;
  snippetStart: number;
}

export interface SearchResult {
  query: string;
  total: number;
  limit: number;
  offset: number;
  hits: SearchHit[];
}

export interface ApiErrorBody {
  error: string;
  code: number;
  errorCode: string;
  details?: Record<string, unknown>;
}

// Passed in router state when a search hit opens a contract.
export interface Focus {
  start: number;
  end: number;
  version: number; // the version the hit was found in
  matchedText: string;
  edit: boolean; // true for "Suggest here": select the hit in the contract, ready to type over
}

export interface DocumentNavState {
  focus?: Focus;
}

// POST /documents/{id}/ask: an answer from the contract's own clauses.
export interface AskCitation {
  passage: number; // which of `passages` it quotes (1-based)
  start: number; // code points in the version answered
  end: number;
  quote: string;
  heading: string;
}

export interface AskPassage {
  number: number;
  start: number;
  end: number;
  heading: string;
  score: number;
}

export interface AskResult {
  documentId: string;
  version: number; // the version answered: citation positions refer to its text
  question: string;
  // answered: the contract answers it. related: it doesn't, but covers a
  // closely related point (described in `answer`). not_covered: nothing relevant.
  coverage: 'answered' | 'related' | 'not_covered';
  found: boolean; // coverage === 'answered'
  answer: string;
  citations: AskCitation[];
  passages: AskPassage[];
  model: string;
}
