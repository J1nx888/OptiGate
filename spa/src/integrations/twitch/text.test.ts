import { describe, expect, it } from 'vitest';

import i18n from '@/i18n';
import CURATED from '@/pages/integrations/curated/text.ts?raw';

// A folder's keys aren't in the compiled-in types (i18next.d.ts).
const t = i18n.t as unknown as (key: string, options?: Record<string, unknown>) => string;

describe("Twitch's text in the shared namespaces", () => {
  it('words its API messages and its Activity codes', () => {
    expect(t('server:twitch.enable.on')).toBe(
      'Twitch integration is on. Switch it on for the people who should use it.',
    );
    expect(t('server:twitch.labels.saved', { name: 'Sam' })).toBe(
      'Saved the labels Sam may watch.',
    );
    // The shared codes are still there beside it.
    expect(t('server:youtube.enable.on')).not.toBe('youtube.enable.on');
    expect(t('report:reasons.tw_not_approved')).toBe("This Twitch channel isn't approved.");
  });
});

// Every key the page's files look up, by a literal t('...') or text('...').
const SOURCES = import.meta.glob<string>(['./*.tsx', '!./*.test.tsx'], {
  query: '?raw',
  import: 'default',
  eager: true,
});

describe("The Twitch page's text", () => {
  it('has English for every key the page uses', () => {
    const keys = new Set<string>();
    for (const source of Object.values(SOURCES)) {
      for (const match of source.matchAll(/\b(?:t|text)\(\s*'([a-z_.]+)'/g))
        keys.add(match[1] ?? '');
    }
    expect(keys.size).toBeGreaterThan(100);
    const missing = [...keys].filter(
      (key) => !i18n.exists(`twitch:${key}`) && !i18n.exists(`twitch:${key}_other`),
    );
    expect(missing).toEqual([]);
  });

  it('has every key the shared curated cards read (Twitch has no usage card)', () => {
    const keys = [...CURATED.matchAll(/\| '([a-z_.]+)'/g)].map((m) => m[1] ?? '');
    expect(keys.length).toBeGreaterThan(40);
    const missing = keys.filter(
      (key) =>
        !key.startsWith('usage.') &&
        !i18n.exists(`twitch:${key}`) &&
        !i18n.exists(`twitch:${key}_other`),
    );
    expect(missing).toEqual([]);
  });
});
