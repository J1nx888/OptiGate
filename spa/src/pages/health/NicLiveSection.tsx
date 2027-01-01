import Button from '@mui/material/Button';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { LineChart } from '@mui/x-charts/LineChart';
import { DateTime } from 'luxon';
import { useId, useState } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import { healthKeys, type NicLive, type NicLiveSecond, setNicLive } from '@/api/endpoints/health';
import { StatusChip } from '@/components/badges';
import { type Column, DataTable } from '@/components/DataTable';
import { Hint } from '@/components/SectionCard';
import { formatTimeIn, formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useActionMutation } from '@/hooks/useActionMutation';
import { formatNumber } from '@/i18n/formatNumber';

import { RICH } from './richText';

const CHART_HEIGHT = 160;

type LossyRow = NicLive['lossy'][number];

/** One measure over the recorded seconds: one series, one axis (two
 *  measures of different scale get a chart each, on the same time axis). */
function SecondsChart({
  label,
  seconds,
  value,
}: {
  label: string;
  seconds: NicLiveSecond[];
  value: (s: NicLiveSecond) => number;
}) {
  const zone = useHouseholdZone();
  return (
    <div>
      <Typography variant="body2" component="h4" sx={{ fontWeight: 600 }}>
        {label}
      </Typography>
      <LineChart
        height={CHART_HEIGHT}
        xAxis={[
          {
            scaleType: 'time',
            data: seconds.map((s) => new Date(s.at)),
            valueFormatter: (d: Date) => formatTimeIn(DateTime.fromJSDate(d).setZone(zone)),
          },
        ]}
        yAxis={[{ tickMinStep: 1, width: 64, valueFormatter: (v: number) => formatNumber(v) }]}
        series={[{ label, data: seconds.map(value), showMark: false, curve: 'linear' }]}
        hideLegend
      />
    </div>
  );
}

/** Live network-card loss monitoring on the Network card (internal #148): the
 *  switch, a chart of the newest half hour, and every second with losses. */
export function NicLiveSection({
  live,
  collectorRunning,
}: {
  live: NicLive;
  collectorRunning: boolean;
}) {
  const { t } = useTranslation('health');
  const zone = useHouseholdZone();
  const toggle = useActionMutation({ mutationFn: setNicLive, invalidate: [healthKeys.view] });
  // While off, the last run's samples stay for 24 hours: folded away, not gone.
  const [showOld, setShowOld] = useState(false);
  const oldId = useId();
  const shown = live.total > 0 && (live.on || showOld);

  const columns: Column<LossyRow>[] = [
    {
      id: 'at',
      header: t('nic.live.columns.at'),
      // To the second: a row is one second.
      cell: (r) => formatTimestamp(r.at, zone, { seconds: true }),
      sortKind: 'date',
      sortValue: (r) => r.at,
      nowrap: true,
    },
    {
      id: 'packets',
      header: t('nic.live.columns.packets'),
      cell: (r) => formatNumber(r.packets),
      sortKind: 'num',
      sortValue: (r) => r.packets,
      align: 'right',
    },
    {
      id: 'lost',
      header: t('nic.live.columns.lost'),
      cell: (r) => formatNumber(r.lost),
      sortKind: 'num',
      sortValue: (r) => r.lost,
      align: 'right',
    },
    {
      id: 'note',
      header: t('nic.live.columns.note'),
      cell: (r) => (r.flagged ? <StatusChip tone="pending" label={t('nic.live.flagged')} /> : null),
      sortKind: 'num',
      sortValue: (r) => (r.flagged ? 1 : 0),
    },
  ];

  return (
    <Stack spacing={1.5} id="nicLive">
      <Typography variant="subtitle1" component="h3">
        {t('nic.live.title')}
      </Typography>
      <Hint>{t('nic.live.about')}</Hint>
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
        <Button
          size="small"
          variant={live.on ? 'outlined' : 'contained'}
          color={live.on ? 'error' : 'primary'}
          disabled={toggle.isPending || (!live.on && !collectorRunning)}
          onClick={() => {
            toggle.mutate(!live.on);
          }}
        >
          {live.on ? t('nic.live.stop') : t('nic.live.start')}
        </Button>
        {live.on && live.until && (
          <StatusChip
            tone="allowed"
            label={t('nic.live.on_until', { until: formatTimestamp(live.until, zone) })}
          />
        )}
      </Stack>
      {!live.on && !collectorRunning && <Hint>{t('nic.live.no_collector')}</Hint>}
      {live.on && live.total === 0 && <Hint>{t('nic.live.waiting')}</Hint>}
      {!live.on && live.total > 0 && (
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
            {showOld ? t('nic.live.hide_old') : t('nic.live.show_old', { count: live.total })}
          </Link>
        </div>
      )}
      {shown && (
        <Stack spacing={1.5} id={oldId}>
          <SecondsChart
            label={t('nic.live.packets_chart')}
            seconds={live.chart}
            value={(s) => s.packets}
          />
          <SecondsChart
            label={t('nic.live.lost_chart')}
            seconds={live.chart}
            value={(s) => s.lost}
          />
          {live.lossy_total === 0 ? (
            <Hint>{t('nic.live.none_lost')}</Hint>
          ) : (
            <>
              <Typography variant="body2" component="h4" sx={{ fontWeight: 600 }}>
                {t('nic.live.lossy_title', { count: live.lossy_total })}
              </Typography>
              <DataTable
                tableId="nicLiveLossy"
                ariaLabel={t('nic.live.lossy_title', { count: live.lossy_total })}
                columns={columns}
                rows={live.lossy}
                getRowId={(r) => r.at}
                emptyText=""
              />
              {live.lossy.length < live.lossy_total && (
                <Hint>
                  {t('nic.live.lossy_shown', { shown: live.lossy.length, total: live.lossy_total })}
                </Hint>
              )}
              <Hint>
                <Trans t={t} i18nKey="nic.live.flag_hint" components={RICH} />
              </Hint>
            </>
          )}
        </Stack>
      )}
    </Stack>
  );
}
