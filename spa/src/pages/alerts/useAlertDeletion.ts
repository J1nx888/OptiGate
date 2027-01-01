import { useMutation } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import { awayApi, type SafetyFinding } from '@/api/endpoints/awayFromHome';
import type { Notice } from '@/api/types';
import { useConfirm } from '@/hooks/useConfirm';
import { pushNotice } from '@/stores/noticeStore';

import { useAlertCache } from './useAlertCache';

/** In the server's words for one alert, and for several cleared at once. */
const deleted = (count: number): Notice =>
  count === 1
    ? { code: 'managed.safety.alert_deleted', text: '', params: {}, level: 'success' }
    : {
        code: 'managed.safety.alerts_cleared',
        text: '',
        params: { cleared: count },
        level: 'success',
      };

/** Deleting safety alerts from the box: always asked first, as their text is
 *  the only record of which file it was. */
export function useAlertDeletion() {
  const { t } = useTranslation('away');
  const confirm = useConfirm();
  const cache = useAlertCache();
  const remove = useMutation({
    mutationFn: async (alerts: readonly SafetyFinding[]) => {
      for (const { id, device_id } of alerts) {
        await awayApi.deleteSafetyFinding({ deviceId: device_id, alertId: id });
        // One at a time: if a later one fails, the list says which are left.
        cache.remove([id]);
      }
    },
    onSuccess: (_result, alerts) => {
      pushNotice(deleted(alerts.length));
    },
    onSettled: cache.reload,
  });
  const clear = useMutation({
    mutationFn: awayApi.clearSafetyFindings,
    onSuccess: ({ notice }, { ids }) => {
      pushNotice(notice);
      cache.remove(ids);
    },
    onSettled: cache.reload,
  });
  const keepForAReport = (alerts: readonly SafetyFinding[]) => {
    const count = alerts.filter((alert) => alert.kind === 'sexual_path').length;
    return count > 0 ? [t('safety.alerts.delete_alert.keep_for_report', { count })] : [];
  };

  return {
    /** `unopened`: how many of them no parent opened. */
    ask: async (alerts: readonly SafetyFinding[], unopened: number) => {
      const count = alerts.length;
      const hasPicture = alerts.some((alert) => alert.has_photo);
      const sure = await confirm({
        title: t('safety.alerts.delete_alert.title', { count }),
        body: t(
          hasPicture
            ? 'safety.alerts.delete_alert.with_picture'
            : 'safety.alerts.delete_alert.text',
          { count },
        ),
        points: [
          ...(unopened > 0 ? [t('safety.alerts.delete_alert.unopened', { count: unopened })] : []),
          ...keepForAReport(alerts),
        ],
        confirmLabel: t('safety.alerts.delete_alert.confirm', { count }),
      });
      if (sure) remove.mutate(alerts);
    },
    /** One phone's handled ones, together. */
    askToClear: async (deviceId: number, handled: readonly SafetyFinding[]) => {
      const sure = await confirm({
        title: t('safety.alerts.clear_title', { count: handled.length }),
        body: t('safety.alerts.clear_body'),
        points: keepForAReport(handled),
        confirmLabel: t('safety.alerts.clear_confirm'),
      });
      if (sure) clear.mutate({ deviceId, ids: handled.map((alert) => alert.id) });
    },
    pending: remove.isPending || clear.isPending,
    failed: remove.isError || clear.isError,
  };
}
