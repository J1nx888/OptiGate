import { Settings } from 'luxon';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { formatClock, formatTimestamp } from './format';
import { formattingLocale } from './locale';

describe('formattingLocale', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });
  it("uses the browser's own variant of the UI language", () => {
    vi.stubGlobal('navigator', { languages: ['en-GB', 'en-US'], language: 'en-GB' });
    expect(formattingLocale('en')).toBe('en-GB');
  });
  it('skips browser languages the UI is not in, so day names match the page', () => {
    vi.stubGlobal('navigator', { languages: ['fr-FR', 'en-AU'], language: 'fr-FR' });
    expect(formattingLocale('en')).toBe('en-AU');
    vi.stubGlobal('navigator', { languages: ['fr-FR'], language: 'fr-FR' });
    expect(formattingLocale('en')).toBe('en');
  });
});

describe('formatting follows the locale', () => {
  const before = Settings.defaultLocale;
  afterEach(() => {
    Settings.defaultLocale = before;
  });
  it('en-GB: day first, 24-hour clock', () => {
    Settings.defaultLocale = 'en-GB';
    expect(formatTimestamp('2026-09-24T20:00:00Z', 'Europe/London')).toBe('24/09/2026, 21:00 BST');
    expect(formatClock('18:30')).toBe('18:30');
  });
  it('en-US: month first, AM/PM', () => {
    Settings.defaultLocale = 'en-US';
    expect(formatClock('18:30')).toBe('6:30 PM');
    expect(formatClock('bad')).toBe('bad');
  });
});
