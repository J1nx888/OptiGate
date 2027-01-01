import { describe, expect, it } from 'vitest';

import { safeNext } from './safeNext';

describe('safeNext', () => {
  it.each([
    [null, '/home'],
    ['/users/3?page=2', '/users/3?page=2'],
    ['//evil.example', '/home'],
    ['https://evil.example', '/home'],
    ['/\\evil.example', '/home'],
  ])('%s -> %s', (raw, expected) => {
    expect(safeNext(raw)).toBe(expected);
  });
});
