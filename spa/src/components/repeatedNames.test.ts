import { describe, expect, it } from 'vitest';

import { repeatedNames } from './repeatedNames';

describe('repeatedNames', () => {
  it('gives the names that occur more than once', () => {
    expect(repeatedNames(['Calendar', 'Chess', 'Calendar'])).toEqual(new Set(['Calendar']));
  });

  it('ignores case, and gives each name as it was', () => {
    expect(repeatedNames(['Calendar', 'calendar', 'Chess'])).toEqual(
      new Set(['Calendar', 'calendar']),
    );
  });

  it('gives none when every name is different', () => {
    expect(repeatedNames(['Calendar', 'Chess'])).toEqual(new Set());
  });
});
