import { afterEach, describe, expect, it } from 'vitest';

import { loadPageFiles, PageFilesMissing, takeReload } from './pageFiles';

describe('a page whose files are gone', () => {
  afterEach(() => {
    sessionStorage.clear();
  });

  it('is told apart from a page that failed in another way', async () => {
    await expect(loadPageFiles(() => Promise.reject(new TypeError('404')))).rejects.toThrow(
      PageFilesMissing,
    );
    await expect(loadPageFiles(() => Promise.resolve('page'))).resolves.toBe('page');
    expect(takeReload(new Error('it threw'), 'index-1.js')).toBe(false);
  });

  it('reloads the tab once for each version', () => {
    const missing = new PageFilesMissing();

    expect(takeReload(missing, 'index-1.js')).toBe(true);
    expect(takeReload(missing, 'index-1.js')).toBe(false);
    expect(takeReload(missing, 'index-2.js')).toBe(true);
  });
});
