import { useTranslation } from 'react-i18next';

import type { CuratedText } from '../curated/text';
import type { MoreSearchesText, PageText } from '../layout/text';

type YouTubeKey = Parameters<CuratedText | PageText | MoreSearchesText>[0];

/** YouTube's text for the shared pieces: `youtube.` keys. */
export function useYouTubeText(): (key: YouTubeKey, options?: Record<string, unknown>) => string {
  const { t } = useTranslation('integrations');
  return (key, options) => t(`youtube.${key}`, options ?? {});
}
