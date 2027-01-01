import { useTranslation } from 'react-i18next';

import { useMetaQuery } from '@/api/endpoints/meta';
import { looseT } from '@/i18n/looseT';

export interface HealthAlert {
  /** Red when something needs fixing, amber when something is worth a look. */
  color: 'error' | 'warning';
  /** "1 thing needs fixing", "2 things worth a look". */
  text: string;
}

/** What the menu (and Home) says about System > Health, from /meta; null
 *  when everything is fine. */
export function useHealthAlert(): HealthAlert | null {
  const { t } = useTranslation('nav');
  const meta = useMetaQuery();
  if (!meta.data) return null;
  const { interception_down, health_problems, health_warnings } = meta.data;
  if (interception_down || health_problems) {
    return {
      color: 'error',
      text: t('health_alert.problems', { count: Math.max(1, health_problems) }),
    };
  }
  if (health_warnings) {
    return { color: 'warning', text: t('health_alert.warnings', { count: health_warnings }) };
  }
  return null;
}

export interface RequestAlerts {
  /** Every integration's waiting requests together. */
  total: number;
  /** Per integration with any: "2 YouTube requests waiting". */
  texts: string[];
  /** An integration folder's own count, by key. */
  byFolder: Record<string, number>;
}

/** Words an integration folder's waiting requests, by its `requests_alert` text. */
export function useFolderRequestText(): (folder: string, count: number) => string {
  const { t } = useTranslation('nav');
  return (folder, count) =>
    looseT(t, `${folder}:requests_alert`, `${folder}: ${String(count)}`, { count });
}

/** Kids' requests waiting for a parent, from /meta: YouTube's and each
 *  integration folder's. */
export function useRequestAlerts(): RequestAlerts {
  const { t } = useTranslation('nav');
  const folderText = useFolderRequestText();
  const meta = useMetaQuery();
  const youtube = meta.data?.youtube_pending_requests ?? 0;
  const byFolder = meta.data?.integration_requests ?? {};
  const texts = youtube ? [t('youtube_alert', { count: youtube })] : [];
  let total = youtube;
  for (const [key, count] of Object.entries(byFolder)) {
    if (!count) continue;
    total += count;
    texts.push(folderText(key, count));
  }
  return { total, texts, byFolder };
}
