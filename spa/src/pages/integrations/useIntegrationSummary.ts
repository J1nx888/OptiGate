import { useTranslation } from 'react-i18next';

import { looseT } from '@/i18n/looseT';
import { INTEGRATION_TEXT } from '@/integrations/text';

const SUMMARY = 'page.summary';

/** What an integration does, in a line, from its own text: a folder's, or
 *  integrations.json's for a built-in one. */
export function useIntegrationSummary(): (key: string) => string {
  const { t } = useTranslation();
  return (key) =>
    looseT(t, key in INTEGRATION_TEXT ? `${key}:${SUMMARY}` : `integrations:${key}.${SUMMARY}`, '');
}
