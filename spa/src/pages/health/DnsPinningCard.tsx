import Button from '@mui/material/Button';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useId, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import {
  type DnsPinning,
  type DnsPinningRow,
  healthKeys,
  setDnsPinningMode,
} from '@/api/endpoints/health';
import { AppLink } from '@/components/AppLink';
import { useRemote } from '@/auth/useRemote';
import { AtHomeOnlyNote } from '@/components/AtHomeOnly';
import { StatusChip } from '@/components/badges';
import { type Column, DataTable } from '@/components/DataTable';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

import { CardTitle } from './CardTitle';
import { RICH } from './richText';

/** DNS-pinned connections (internal #134): report-only status, the on/off
 *  switch, and the latest findings. */
export function DnsPinningCard({ pin }: { pin: DnsPinning }) {
  const { t } = useTranslation('health');
  const zone = useHouseholdZone();
  const toggle = useActionMutation({
    mutationFn: setDnsPinningMode,
    invalidate: [healthKeys.view],
  });
  const reporting = pin.mode === 'report';
  const remote = useRemote();
  // While off, findings from before it was turned off stay until they
  // expire (24 h after each one's latest attempt): folded away, not gone.
  const [showOld, setShowOld] = useState(false);
  const oldId = useId();
  const tableShown = pin.rows.length > 0 && (reporting || showOld);
  const at = formatTimestamp(pin.status?.at, zone);

  let statusText = null;
  if (reporting) {
    if (!pin.status) statusText = t('dns_pinning.waiting');
    else if (pin.stale)
      statusText = <Trans t={t} i18nKey="dns_pinning.stale" values={{ at }} components={RICH} />;
    else if (!pin.status.learner_alive)
      statusText = <Trans t={t} i18nKey="dns_pinning.learner_down" components={RICH} />;
    else
      statusText = t('dns_pinning.checking', {
        addresses: pin.status.addresses ?? 0,
        replies: pin.status.replies ?? 0,
        at,
      });
  }

  const statusTone = { recorded: 'pending', blocked: 'blocked', expected: 'allowed' } as const;
  const columns: Column<DnsPinningRow>[] = [
    {
      id: 'device',
      header: t('dns_pinning.columns.device'),
      cell: (r) =>
        r.device_id !== null ? (
          <AppLink to={`/devices/${String(r.device_id)}`}>{r.device_name}</AppLink>
        ) : (
          r.device_ip
        ),
      sortKind: 'text',
      sortValue: (r) => r.device_name ?? r.device_ip,
    },
    {
      id: 'destination',
      header: t('dns_pinning.columns.destination'),
      cell: (r) => <code>{r.dst_ip}</code>,
      sortKind: 'ip',
      sortValue: (r) => r.dst_ip,
    },
    {
      id: 'traffic',
      header: t('dns_pinning.columns.traffic'),
      cell: (r) => r.traffic,
      sortKind: 'text',
      sortValue: (r) => r.traffic,
    },
    {
      id: 'attempts',
      header: t('dns_pinning.columns.attempts'),
      cell: (r) => r.attempts,
      sortKind: 'num',
      sortValue: (r) => r.attempts,
      align: 'right',
    },
    {
      id: 'status',
      header: t('dns_pinning.columns.status'),
      cell: (r) => (
        <StatusChip tone={statusTone[r.status]} label={t(`dns_pinning.statuses.${r.status}`)} />
      ),
      sortKind: 'text',
      sortValue: (r) => r.status,
    },
    {
      id: 'last_attempt',
      header: t('dns_pinning.columns.last_attempt'),
      cell: (r) => <Timestamp value={r.last_attempt} />,
      sortKind: 'date',
      sortValue: (r) => r.last_attempt,
      nowrap: true,
    },
  ];

  return (
    <SectionCard
      id="dnsPinning"
      title={<CardTitle title={t('dns_pinning.title')} subtitle={t('dns_pinning.subtitle')} />}
    >
      <Stack direction="row" spacing={1} sx={{ alignItems: 'baseline', flexWrap: 'wrap' }}>
        <StatusChip
          tone={reporting ? 'allowed' : 'pending'}
          label={reporting ? t('dns_pinning.report_only') : t('dns_pinning.off')}
        />
        {statusText && <Typography component="span">— {statusText}</Typography>}
      </Stack>
      {reporting && pin.status?.snapshot_error && (
        <Hint>{t('dns_pinning.snapshot_error', { error: pin.status.snapshot_error })}</Hint>
      )}
      <Hint>
        <Trans
          t={t}
          i18nKey="dns_pinning.about"
          components={{ ...RICH, expected: <AppLink to="/domains/advanced" /> }}
        />
      </Hint>
      {reporting && (
        <Typography>
          {pin.blocking_devices > 0
            ? t('dns_pinning.blocking', { count: pin.blocking_devices })
            : t('dns_pinning.blocking_none')}
          {pin.total > 0 && ` ${t('dns_pinning.counts', pin.counts)}`}
        </Typography>
      )}
      <AtHomeOnlyNote />
      <div>
        <Button
          size="small"
          variant={reporting ? 'outlined' : 'contained'}
          color={reporting ? 'error' : 'primary'}
          disabled={toggle.isPending || remote}
          onClick={() => {
            toggle.mutate(reporting ? 'off' : 'report');
          }}
        >
          {reporting ? t('dns_pinning.turn_off') : t('dns_pinning.start')}
        </Button>
      </div>
      {!reporting && pin.rows.length > 0 && (
        <div>
          <Link
            component="button"
            type="button"
            variant="body2"
            aria-expanded={showOld}
            aria-controls={oldId}
            onClick={() => {
              setShowOld(!showOld);
            }}
          >
            {showOld ? t('dns_pinning.hide_old') : t('dns_pinning.show_old', { count: pin.total })}
          </Link>
        </div>
      )}
      {tableShown && (
        <div id={oldId}>
          <DataTable
            tableId="dnsUnpinnedTable"
            ariaLabel={t('dns_pinning.title')}
            columns={columns}
            rows={pin.rows}
            getRowId={(r) => `${r.device_ip}|${r.dst_ip}|${r.traffic}`}
            emptyText=""
          />
          <Hint>{t('dns_pinning.shown', { shown: pin.rows.length, total: pin.total })}</Hint>
        </div>
      )}
      {pin.rows.length === 0 && reporting && pin.status && <Hint>{t('dns_pinning.nothing')}</Hint>}
    </SectionCard>
  );
}
