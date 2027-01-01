import i18n from 'i18next';
import { Settings as LuxonSettings } from 'luxon';
import { initReactI18next } from 'react-i18next';

import { formattingLocale } from '../datetime/locale';
import { INTEGRATION_TEXT } from '../integrations/text';

export const defaultNS = 'common';

export const supportedLanguages = ['en'] as const;

/** A shared namespace with each integration folder's own part of it (its
 *  text.json section of the same name) merged in: `report` (reasons,
 *  unapprovable) so the shared Activity page words a folder's
 *  reason codes, and `server` so a folder's API messages are translated
 *  like everyone else's. */
export function withFolderSection<T extends object>(base: T, name: 'report' | 'server'): T {
  const merged = { ...base } as Record<string, unknown>;
  for (const text of Object.values(INTEGRATION_TEXT)) {
    const sections = (text[name] ?? {}) as Record<string, Record<string, unknown>>;
    for (const [key, entries] of Object.entries(sections)) {
      merged[key] = { ...(merged[key] as Record<string, unknown> | undefined), ...entries };
    }
  }
  return merged as T;
}

/** Starts i18next with one page's namespaces (internal #360): each page loads
 *  only the translations it uses, plus every integration folder's own text
 *  (spa/src/integrations/text.ts). */
export function initI18n(namespaces: Readonly<Record<string, object>>): typeof i18n {
  void i18n.use(initReactI18next).init({
    lng: 'en',
    fallbackLng: 'en',
    supportedLngs: [...supportedLanguages],
    defaultNS,
    ns: [...Object.keys(namespaces), ...Object.keys(INTEGRATION_TEXT)],
    resources: { en: { ...INTEGRATION_TEXT, ...namespaces } },
    // Resources are bundled, so initialise synchronously: the first render
    // already has translations. (Option name in i18next >= 24.)
    initAsync: false,
    interpolation: { escapeValue: false }, // React escapes; never use dangerouslySetInnerHTML with t()
  });

  // Luxon formats dates and times in the browser's locale for the UI
  // language (en-US: 10/02/2026, 6:00 PM).
  LuxonSettings.defaultLocale = formattingLocale(i18n.language);
  i18n.on('languageChanged', (lng) => {
    LuxonSettings.defaultLocale = formattingLocale(lng);
    document.documentElement.lang = lng;
  });
  return i18n;
}
