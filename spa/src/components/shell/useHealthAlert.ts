import { useTranslation } from 'react-i18next';

import { useMetaQuery } from '@/api/endpoints/meta';

export interface HealthAlert {
  /** Red when something needs fixing, amber when something is worth a look. */
  color: 'error' | 'warning';
  /** "1 thing needs fixing", "2 things worth a look". */
  text: string;
}

/** What the sidebar (and the phone's menu button) says about Health →
 *  Overview, from /meta; null when everything is fine. */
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

/** What the phone's menu button carries while the sidebar is hidden:
 *  the Health alert and/or kids' YouTube requests waiting. Health's colour
 *  wins (a red problem outranks an amber request). */
export function useMenuAlert(): HealthAlert | null {
  const { t } = useTranslation('nav');
  const meta = useMetaQuery();
  const health = useHealthAlert();
  const requests = meta.data?.youtube_pending_requests ?? 0;
  const parts: string[] = [];
  if (health) parts.push(`${t('health')}: ${health.text}`);
  if (requests) parts.push(t('youtube_alert', { count: requests }));
  if (!parts.length) return null;
  return { color: health?.color ?? 'warning', text: parts.join('; ') };
}
