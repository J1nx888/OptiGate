export type SortKind = 'text' | 'num' | 'date' | 'ip';

type Raw = string | number | null | undefined;

const MISSING = new Set(['', '—', '-', 'never']);

function isMissing(value: Raw): boolean {
  return (
    value === null ||
    value === undefined ||
    (typeof value === 'string' && MISSING.has(value.trim().toLowerCase()))
  );
}

function ipKey(value: string): number {
  const m = /(\d+)\.(\d+)\.(\d+)\.(\d+)/.exec(value);
  if (!m) return Number.NaN;
  return ((Number(m[1]) * 256 + Number(m[2])) * 256 + Number(m[3])) * 256 + Number(m[4]);
}

function numericKey(value: string | number, kind: SortKind): number {
  if (typeof value === 'number') return value;
  if (kind === 'ip') return ipKey(value);
  if (kind === 'date') return Date.parse(value); // API timestamps are ISO-8601 UTC
  const m = /-?\d+(?:\.\d+)?/.exec(value); // first number in the cell, like the legacy engine
  return m ? Number.parseFloat(m[0]) : Number.NaN;
}

/** Type-aware comparison ported from the legacy table sort engine. Missing
 *  values always sort last, whatever the direction (legacy rule). */
export function compareSortValues(a: Raw, b: Raw, kind: SortKind, direction: 1 | -1): number {
  const aMissing = isMissing(a);
  const bMissing = isMissing(b);
  if (aMissing || bMissing) return aMissing === bMissing ? 0 : aMissing ? 1 : -1;
  // Unreachable (isMissing covers null/undefined); narrows the types.
  if (a === null || a === undefined || b === null || b === undefined) return 0;
  if (kind === 'text') {
    return direction * String(a).toLowerCase().localeCompare(String(b).toLowerCase());
  }
  const x = numericKey(a, kind);
  const y = numericKey(b, kind);
  const xNaN = Number.isNaN(x);
  const yNaN = Number.isNaN(y);
  if (xNaN || yNaN) return xNaN === yNaN ? 0 : xNaN ? 1 : -1;
  return direction * (x - y);
}
