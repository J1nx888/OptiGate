import { describe, expect, it } from 'vitest';

import { compareSortValues } from './tableSort';

const sort = (values: (string | null)[], kind: 'text' | 'ip' | 'num' | 'date', dir: 1 | -1 = 1) =>
  [...values].sort((a, b) => compareSortValues(a, b, kind, dir));

describe('compareSortValues', () => {
  it('sorts IPs numerically, not as text', () => {
    expect(sort(['192.168.1.12', '192.168.1.9'], 'ip')).toEqual(['192.168.1.9', '192.168.1.12']);
  });
  it('keeps missing values last in both directions', () => {
    expect(sort(['b', '—', 'a', null], 'text', 1)).toEqual(['a', 'b', '—', null]);
    expect(sort(['b', 'Never', 'a'], 'text', -1)).toEqual(['b', 'a', 'Never']);
  });
  it('sorts by the first number in a cell', () => {
    expect(sort(['10 assigned', '9 assigned'], 'num')).toEqual(['9 assigned', '10 assigned']);
  });
  it('sorts ISO timestamps chronologically, unparseable ones last', () => {
    expect(sort(['2026-09-24T20:00:00Z', 'garbage', '2026-01-02T00:00:00Z'], 'date', -1)).toEqual([
      '2026-09-24T20:00:00Z',
      '2026-01-02T00:00:00Z',
      'garbage',
    ]);
  });
});
