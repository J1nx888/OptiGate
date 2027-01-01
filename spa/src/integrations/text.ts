import { useTranslation } from 'react-i18next';

import { looseT } from '@/i18n/looseT';

import { folderName } from './folders';

/** Each integration folder's text (its text.json), by folder name: the
 *  folder's own i18n namespace. Its `nav` key names its sidebar entry and
 *  its pages' titles. */
export const INTEGRATION_TEXT: Readonly<Record<string, Record<string, unknown>>> =
  Object.fromEntries(
    Object.entries(
      import.meta.glob<Record<string, unknown>>('./*/text.json', {
        eager: true,
        import: 'default',
      }),
    ).flatMap(([path, text]) => {
      const name = folderName(path);
      return name ? [[name, text]] : [];
    }),
  );

export type IntegrationText = (key: string, options?: Record<string, unknown>) => string;

/** A folder's own text. Its namespace isn't in the compiled-in resources
 *  (i18next.d.ts), so a missing key shows as itself instead of failing to
 *  compile; the folder's tests check its text. */
export function useIntegrationText(name: string): IntegrationText {
  const { t } = useTranslation();
  return (key, options = {}) => looseT(t, `${name}:${key}`, key, options);
}

/** Whether a folder's text has `key` (dotted), for wording that only
 *  some folders give (a Kids Dashboard tile's note). */
export function hasIntegrationText(name: string, key: string): boolean {
  let node: unknown = INTEGRATION_TEXT[name];
  for (const part of key.split('.')) {
    if (typeof node !== 'object' || node === null) return false;
    node = (node as Record<string, unknown>)[part];
  }
  return typeof node === 'string';
}
