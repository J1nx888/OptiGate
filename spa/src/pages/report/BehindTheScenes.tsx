import Box from '@mui/material/Box';
import Stack from '@mui/material/Stack';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import {
  type ReportParams,
  type ReportTraffic,
  type TrafficRule,
  useReportDnsActivityQuery,
} from '@/api/endpoints/report';
import type { TimePeriod } from '@/api/types';
import { AppLink } from '@/components/AppLink';
import { type Column, DataTable } from '@/components/DataTable';
import { QueryState } from '@/components/QueryState';
import { RememberedAccordion } from '@/components/RememberedAccordion';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useBarAxis } from '@/components/timeRange';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useScrollToHash } from '@/hooks/useScrollToHash';
import { formatNumber } from '@/i18n/formatNumber';

import { HouseholdNames } from './HouseholdNames';
import { HourBars, LookupBars, StopsByName, Trend } from './TrafficCharts';

/** What links to this part name (Health's DNS server card). */
export const LOOKUPS_ANCHOR = 'dns-activity';

/** The busiest devices a folded part names. */
const NAMED_DEVICES = 3;

type Device = ReportTraffic['devices'][number];

/** Every name looked up (internal #145, internal #500): OptiGate's own counts, which
 *  follow who and the period and never the other filters, and the DNS
 *  server's names for the whole household. */
export function BehindTheScenes({ params, period }: { params: ReportParams; period: TimePeriod }) {
  const { t } = useTranslation('report');
  const query = useReportDnsActivityQuery(params);
  useScrollToHash(query.isSuccess);
  return (
    <Box id={LOOKUPS_ANCHOR}>
      <QueryState query={query}>
        {({ traffic, household }) => (
          <>
            <Lookups traffic={traffic} period={period} />
            {traffic.counted_from && <Parts traffic={traffic} />}
            <Part id="household" summary={t('lookups.household.summary')}>
              <HouseholdNames household={household} />
            </Part>
          </>
        )}
      </QueryState>
    </Box>
  );
}

/** One decimal, as the server rounds its own share. */
function shareOf(part: number, whole: number): number {
  return whole ? Math.round((part / whole) * 1000) / 10 : 0;
}

function Lookups({ traffic, period }: { traffic: ReportTraffic; period: TimePeriod }) {
  const { t } = useTranslation('report');
  const zone = useHouseholdZone();
  const xAxis = useBarAxis(traffic.bars, traffic.unit);
  const { lookups, counted_from: countedFrom } = traffic;
  const blocked = lookups.unwanted + lookups.own_rules + lookups.system;
  return (
    <SectionCard title={t('lookups.title')}>
      {countedFrom ? (
        <>
          <div>
            {t('lookups.total', {
              total: formatNumber(lookups.count),
              blocked: formatNumber(blocked),
              pct: formatNumber(shareOf(blocked, lookups.count)),
            })}
            <Hint>
              {t('lookups.body', {
                unwanted: formatNumber(lookups.unwanted),
                own: formatNumber(lookups.own_rules),
                system: formatNumber(lookups.system),
              })}
            </Hint>
          </div>
          <LookupBars
            xAxis={xAxis}
            bars={traffic.bars.map((bar) => ({
              allowed: Math.max(0, bar.lookups - bar.blocked),
              blocked: bar.blocked,
            }))}
          />
          <Hint>
            {t('lookups.hint')}
            {/* UTC timestamps of one shape, so they compare as text. */}
            {traffic.from < period.start && (
              <> {t('lookups.by_hour', { from: formatTimestamp(traffic.from, zone) })}</>
            )}
            {countedFrom > traffic.from && (
              <> {t('lookups.counted_from', { when: formatTimestamp(countedFrom, zone) })}</>
            )}
          </Hint>
        </>
      ) : (
        <Hint>{t('lookups.not_counting')}</Hint>
      )}
    </SectionCard>
  );
}

function Parts({ traffic }: { traffic: ReportTraffic }) {
  const { t, i18n } = useTranslation('report');
  const { unwanted, own_rules: own, bars } = traffic;
  const ruleName = ({ rule, name }: TrafficRule) => name ?? t(`lookups.own.rules.${rule}`);
  const busiest = traffic.devices
    .slice(0, NAMED_DEVICES)
    .map(({ name }) => name ?? t('lookups.devices.no_device'));
  return (
    <>
      <Part
        id="unwanted"
        summary={t('lookups.unwanted.summary', { count: formatNumber(unwanted.count) })}
      >
        <Hint>
          {t('lookups.unwanted.body', {
            unwanted: formatNumber(unwanted.count),
            regular: formatNumber(unwanted.regular),
            pct: formatNumber(unwanted.pct ?? 0),
          })}
        </Hint>
        <Trend
          label={t('lookups.unwanted.trend')}
          traffic={traffic}
          values={bars.map((bar) => shareOf(bar.unwanted, bar.regular))}
          tone="warning"
        />
        <StopsByName
          title={t('lookups.unwanted.top')}
          rows={traffic.top_unwanted.map(({ domain, count }) => ({ name: domain, count }))}
          tone="warning"
        />
      </Part>
      <Part id="own" summary={t('lookups.own.summary', { count: formatNumber(own.count) })}>
        <Hint>{t('lookups.own.body')}</Hint>
        <Trend
          label={t('lookups.own.trend')}
          traffic={traffic}
          values={bars.map((bar) => bar.own_rules)}
          tone="error"
        />
        <StopsByName
          title={t('lookups.own.by_rule')}
          rows={traffic.by_rule.map((rule) => ({ name: ruleName(rule), count: rule.count }))}
          tone="error"
        />
      </Part>
      <Part id="devices" summary={new Intl.ListFormat(i18n.language).format(busiest)}>
        <DevicesTable devices={traffic.devices} />
      </Part>
      <Part id="hours" summary={t('lookups.hours.summary')}>
        <HourBars hours={traffic.hours} />
        <Hint>{t('lookups.hours.hint')}</Hint>
      </Part>
    </>
  );
}

/** One folded part, which says its main number before it is opened. */
function Part({
  id,
  summary,
  children,
}: {
  id: 'unwanted' | 'own' | 'devices' | 'hours' | 'household';
  summary: string;
  children: ReactNode;
}) {
  const { t } = useTranslation('report');
  return (
    <RememberedAccordion
      id={`activity-${id}`}
      heading="h2"
      title={t(`lookups.${id}.title`)}
      summary={summary}
    >
      <Stack spacing={1.5}>{children}</Stack>
    </RememberedAccordion>
  );
}

/** The devices that looked up the most, for who is chosen above. */
function DevicesTable({ devices }: { devices: Device[] }) {
  const { t } = useTranslation('report');
  const columns: Column<Device>[] = [
    {
      id: 'device',
      header: t('lookups.columns.device'),
      cell: (row) =>
        row.device_id === null ? (
          t('lookups.devices.no_device')
        ) : (
          <AppLink to={`/devices/${String(row.device_id)}`}>{row.name}</AppLink>
        ),
      sortKind: 'text',
      sortValue: (row) => row.name ?? '',
    },
    {
      id: 'lookups',
      header: t('lookups.columns.lookups'),
      cell: (row) => formatNumber(row.lookups),
      sortKind: 'num',
      sortValue: (row) => row.lookups,
      align: 'right',
    },
    {
      id: 'blocked',
      header: t('lookups.columns.blocked'),
      cell: (row) => formatNumber(row.blocked),
      sortKind: 'num',
      sortValue: (row) => row.blocked,
      align: 'right',
    },
  ];
  return (
    <DataTable
      tableId="reportDnsDevices"
      ariaLabel={t('lookups.devices.title')}
      columns={columns}
      rows={devices}
      getRowId={(row) => String(row.device_id ?? row.name ?? '')}
      emptyText={t('lookups.none')}
    />
  );
}
