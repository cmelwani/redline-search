// Code point helpers.
//
// The API counts positions in Unicode code points (Python str indexing).
// JavaScript strings index by UTF-16 units, so "😀" has length 2 in JS but 1
// in the API. Array.from(str) splits a string into code points, so every
// position we send or receive goes through these helpers.

export const codePoints = (s: string): string[] => Array.from(s);

export const cpLength = (s: string): number => Array.from(s).length;

export function cpSlice(s: string, start: number, end: number): string {
  return Array.from(s).slice(start, end).join('');
}

export interface Range {
  start: number;
  end: number;
}
