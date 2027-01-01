import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import {
  type DeviceAlert,
  KIDS_ALERTS_INVALIDATE,
  kidsAlertsApi,
  useKidsAlertsQuery,
} from '@/api/endpoints/kidsAlerts';
import { type Column, DataTable } from '@/components/DataTable';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

/** The browsers and installed apps on this device that turned alerts on
 *  (internal #265). Shown while alerts are on for the household, or while the
 *  device still has some. */
export function DeviceAlertsCard({
  deviceId,
  alerts,
}: {
  deviceId: number;
  alerts: DeviceAlert[];
}) {
  const { t } = useTranslation('devices');
  const confirm = useConfirm();
  const household = useKidsAlertsQuery();
  const remove = useActionMutation({
    mutationFn: kidsAlertsApi.remove,
    invalidate: KIDS_ALERTS_INVALIDATE,
  });
  if (alerts.length === 0 && !household.data?.enabled) return null;

  const onRemove = async (alert: DeviceAlert) => {
    const ok = await confirm({ body: t('alerts.remove_confirm') });
    if (ok) remove.mutate({ deviceId, id: alert.id });
  };

  const columns: Column<DeviceAlert>[] = [
    {
      id: 'where',
      header: t('alerts.where'),
      cell: (a) => t(a.installed ? 'alerts.installed' : 'alerts.browser'),
    },
    {
      id: 'since',
      header: t('alerts.since'),
      cell: (a) => <Timestamp value={a.created_at} />,
    },
    {
      id: 'last',
      header: t('alerts.last'),
      cell: (a) => <Timestamp value={a.last_sent_at} empty={t('alerts.none_yet')} />,
    },
    {
      id: 'actions',
      header: '',
      cell: (a) => (
        <Button
          size="small"
          color="error"
          disabled={remove.isPending}
          onClick={() => void onRemove(a)}
        >
          {t('alerts.remove')}
        </Button>
      ),
    },
  ];

  return (
    <SectionCard title={t('alerts.title')}>
      <Hint>{t('alerts.hint')}</Hint>
      <DataTable
        tableId="deviceAlertsTable"
        ariaLabel={t('alerts.title')}
        columns={columns}
        rows={alerts}
        getRowId={(a) => a.id}
        emptyText={t('alerts.empty')}
      />
    </SectionCard>
  );
}
