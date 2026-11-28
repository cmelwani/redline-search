// Shapes of the Redline API's JSON (camelCase), mirroring app/models.py.
// Every start/end is a position in Unicode code points (see text.ts).

export interface Doc {
  id: string;
  version: number;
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

export interface ChangeResponse extends Doc {
  applied: AppliedChange[];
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
}

export type TextTarget = { text: string; occurrence?: number | 'all'; context?: string };
export type RangeTarget = { start: number; end: number };

export interface ChangeRequest {
  baseVersion: number;
  author?: string;
  authorType?: AuthorType; // the server defaults to "human"
  reason?: string;
  changes: { target: TextTarget | RangeTarget; replacement: string }[];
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
  edit: boolean; // true for "Edit here": open the edit popover on the range
}

export interface DocumentNavState {
  focus?: Focus;
}
