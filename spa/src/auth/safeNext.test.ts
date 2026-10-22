import { describe, expect, it } from 'vitest';

import { safeNext } from './safeNext';

describe('safeNext', () => {
  it.each([
    [null, '/report'],
    ['/users/3?page=2', '/users/3?page=2'],
    ['//evil.example', '/report'],
    ['https://evil.example', '/report'],
    ['/\\evil.example', '/report'],
  ])('%s -> %s', (raw, expected) => {
    expect(safeNext(raw)).toBe(expected);
  });
});
