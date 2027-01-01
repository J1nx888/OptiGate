import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import { devicesApi, type SpoofRow } from '@/api/endpoints/devices';
import { type Column, DataTable } from '@/components/DataTable';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';

import { DEVICE_INVALIDATE } from './shared';

/** The addresses with no internet because a machine there copied a device's MAC or took its address. */
export function SpoofCard({ rows }: { rows: SpoofRow[] }) {
  const { t } = useTranslation('devices');
  const clear = useActionMutation({
    mutationFn: devicesApi.clearSpoof,
    invalidate: DEVICE_INVALIDATE,
  });
  const columns: Column<SpoofRow>[] = [
    {
      id: 'ip',
      header: t('spoof.columns.ip'),
      cell: (q) => <code>{q.ipv4_address}</code>,
      sortKind: 'ip',
      sortValue: (q) => q.ipv4_address,
    },
    {
      id: 'mac',
      header: t('spoof.columns.mac'),
      cell: (q) => (
        <>
          <code>{q.mac_address}</code>
          {q.label && ` (${q.label})`}
        </>
      ),
      sortKind: 'text',
      sortValue: (q) => q.mac_address,
    },
    {
      id: 'detected',
      header: t('spoof.columns.detected'),
      cell: (q) => <Timestamp value={q.detected_at} />,
      sortKind: 'date',
      sortValue: (q) => q.detected_at,
    },
    {
      id: 'last_seen',
      header: t('spoof.columns.last_seen'),
      cell: (q) => <Timestamp value={q.last_seen_at} />,
      sortKind: 'date',
      sortValue: (q) => q.last_seen_at,
    },
    {
      id: 'actions',
      header: '',
      cell: (q) => (
        <Button
          size="small"
          disabled={clear.isPending}
          onClick={() => {
            clear.mutate(q.ipv4_address);
          }}
        >
          {t('spoof.clear')}
        </Button>
      ),
    },
  ];
  return (
    <SectionCard title={t('spoof.title', { count: rows.length })}>
      <Alert severity="error">{t('spoof.alert')}</Alert>
      <Hint>{t('spoof.hint')}</Hint>
      <DataTable
        tableId="spoofQuarantine"
        ariaLabel={t('spoof.aria')}
        columns={columns}
        rows={rows}
        getRowId={(q) => q.ipv4_address}
        emptyText=""
      />
    </SectionCard>
  );
}
