import { describe, expect, it } from 'vitest';

import { NAV_ITEMS } from '@/navigation';
import { SECTIONS } from '@/watch/sections';

import { ADMIN_FOLDERS } from './admin';
import { collect, folderName } from './folders';
import { WATCH_FOLDERS } from './watch';

const pick = (module: unknown) => (module as { ENTRY?: { key: string } }).ENTRY;

describe('integration folders', () => {
  it('takes the folder name from a glob path, only when it can be a key', () => {
    expect(folderName('./example/admin.ts')).toBe('example');
    expect(folderName('./ex_2/text.json')).toBe('ex_2');
    expect(folderName('./Example/admin.ts')).toBeNull();
    expect(folderName('./_hidden/admin.ts')).toBeNull();
    expect(folderName('./a/b/admin.ts')).toBeNull();
  });

  it('collects each folder’s export in name order and skips the rest', () => {
    const found = collect(
      {
        './zeta/admin.ts': { ENTRY: { key: 'zeta' } },
        './alpha/admin.ts': { ENTRY: { key: 'alpha' } },
        './none/admin.ts': {},
        './Bad/admin.ts': { ENTRY: { key: 'Bad' } },
      },
      pick,
    );
    expect(found.map((entry) => entry.key)).toEqual(['alpha', 'zeta']);
  });

  it('refuses an export whose key is not its folder’s name', () => {
    expect(() => collect({ './renamed/admin.ts': { ENTRY: { key: 'other' } } }, pick)).toThrow(
      "integrations/renamed: the key must be 'renamed', not 'other'",
    );
  });

  it('adds the folders after the built-in integrations and changes nothing else', () => {
    const integrations = NAV_ITEMS.flatMap((item) =>
      'children' in item && item.group === 'integrations' ? item.children : [],
    );
    expect(integrations.map((item) => item.key)).toEqual([
      'integrations',
      'away_from_home',
      'youtube',
      'crunchyroll',
      ...ADMIN_FOLDERS.map((folder) => `integration:${folder.key}`),
    ]);
    expect(SECTIONS.map((section) => section.key)).toEqual([
      'youtube',
      ...WATCH_FOLDERS.map((section) => section.key),
    ]);
  });
});
