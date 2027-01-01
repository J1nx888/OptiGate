import { useTranslation } from 'react-i18next';

import type { PageText } from '../layout/text';

/** Crunchyroll's text for the shared pieces: `crunchyroll.` keys. */
export function useCrunchyrollText(): PageText {
  const { t } = useTranslation('integrations');
  return (key, options) => t(`crunchyroll.${key}`, options ?? {});
}
