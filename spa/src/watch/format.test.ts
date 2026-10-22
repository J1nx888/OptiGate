import { describe, expect, it } from 'vitest';

import { formatDuration } from './format';

describe('formatDuration', () => {
  it.each([
    [0, '0:00'],
    [65, '1:05'],
    [3723, '1:02:03'],
    [null, null],
    [-1, null],
  ])('%s -> %s', (input, expected) => {
    expect(formatDuration(input)).toBe(expected);
  });
});

describe('formatPosted', () => {
  it('shows the day a video was posted, or nothing when unknown', async () => {
    const { formatPosted } = await import('./format');
    expect(formatPosted('2026-10-03T12:00:00Z', 'en-US')).toBe('Oct 3, 2026');
    expect(formatPosted(null)).toBeNull();
    expect(formatPosted('not a date')).toBeNull();
  });
});
