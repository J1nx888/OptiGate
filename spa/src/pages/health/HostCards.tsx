import Stack from '@mui/material/Stack';
import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableRow from '@mui/material/TableRow';
import Typography from '@mui/material/Typography';
import type { ReactNode } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import type { ArpStallIncident, HealthView } from '@/api/endpoints/health';
import { AppLink } from '@/components/AppLink';
import { StatusChip, type StatusTone } from '@/components/badges';
import { type Column, DataTable } from '@/components/DataTable';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { elapsedSeconds, formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { looseT } from '@/i18n/looseT';
import { translateDiagnostic, translateOffers } from '@/i18n/translateDiagnostic';

import { formatAge, formatDuration } from './age';
import { CardTitle } from './CardTitle';
import { CommandLine } from './CommandLine';
import { RICH } from './richText';

/** A badge followed by "— text" (the classic `<p><span class="badge">` line). */
function BadgeLine({
  tone,
  label,
  children,
}: {
  tone: StatusTone;
  label: string;
  children?: ReactNode;
}) {
  return (
    <Stack direction="row" spacing={1} sx={{ alignItems: 'baseline', flexWrap: 'wrap' }}>
      <StatusChip tone={tone} label={label} />
      {children && <Typography component="span">— {children}</Typography>}
    </Stack>
  );
}

function Commands({ commands }: { commands: string[] }) {
  return (
    <Stack spacing={0.5}>
      {commands.map((c) => (
        <CommandLine key={c} command={c} />
      ))}
    </Stack>
  );
}

/** A diagnostic message, bold when critical (classic `<strong>`). */
function Finding({ message, critical }: { message: string; critical: boolean }) {
  const { t } = useTranslation('health');
  const text = translateDiagnostic(t, message);
  return <li>{critical ? <strong>{text}</strong> : text}</li>;
}

export function ArpStallsCard({ arp }: { arp: HealthView['arp_stalls'] }) {
  const { t } = useTranslation('health');
  const columns: Column<ArpStallIncident>[] = [
    {
      id: 'device',
      header: t('arp_stalls.columns.device'),
      cell: (r) => r.device_label ?? r.target_mac,
      sortKind: 'text',
      sortValue: (r) => r.device_label ?? r.target_mac,
    },
    {
      id: 'ip',
      header: t('arp_stalls.columns.ip'),
      cell: (r) => r.target_ip,
      sortKind: 'ip',
      sortValue: (r) => r.target_ip,
    },
    {
      id: 'started',
      header: t('arp_stalls.columns.started'),
      cell: (r) => <Timestamp value={r.started_at} seconds />,
      sortKind: 'date',
      sortValue: (r) => r.started_at,
      nowrap: true,
    },
    {
      id: 'duration',
      header: t('arp_stalls.columns.duration'),
      cell: (r) => {
        if (r.ended_at && !r.end_seen) return t('arp_stalls.unknown');
        const seconds = r.started_at ? elapsedSeconds(r.started_at, r.ended_at) : null;
        return seconds === null ? t('arp_stalls.ongoing') : formatDuration(t, seconds);
      },
    },
    {
      id: 'outcome',
      header: t('arp_stalls.columns.outcome'),
      cell: (r) => {
        if (!r.ended_at) return <StatusChip tone="blocked" label={t('arp_stalls.ongoing')} />;
        if (r.resumed_sent_count !== null)
          return <StatusChip tone="allowed" label={t('arp_stalls.recovered')} />;
        if (!r.end_seen)
          return <StatusChip tone="neutral" label={t('arp_stalls.restart_closed')} />;
        return <StatusChip tone="pending" label={r.note ?? ''} />;
      },
      sortKind: 'text',
      sortValue: (r) =>
        !r.ended_at
          ? 'ongoing'
          : r.resumed_sent_count !== null
            ? 'recovered'
            : !r.end_seen
              ? 'restart'
              : (r.note ?? ''),
    },
  ];
  return (
    <SectionCard
      title={<CardTitle title={t('arp_stalls.title')} subtitle={t('arp_stalls.subtitle')} />}
    >
      <BadgeLine
        tone={arp.detector_enabled ? 'allowed' : 'pending'}
        label={arp.detector_enabled ? t('arp_stalls.tracking') : t('arp_stalls.paused')}
      >
        <Trans
          t={t}
          i18nKey="arp_stalls.toggle_from"
          components={{ settings: <AppLink to="/settings/network" /> }}
        />
      </BadgeLine>
      <Hint>
        <Trans t={t} i18nKey="arp_stalls.about" components={RICH} />
      </Hint>
      {arp.incidents.length === 0 ? (
        <Hint>{t('arp_stalls.none')}</Hint>
      ) : (
        <DataTable
          tableId="arpStallTable"
          ariaLabel={t('arp_stalls.title')}
          columns={columns}
          rows={arp.incidents}
          getRowId={(r) => `${r.target_ip}|${r.started_at ?? ''}`}
          emptyText=""
        />
      )}
    </SectionCard>
  );
}

const POLLER_INSTALL = [
  'sudo install -m 755 diagnostic-poller/optigate-diagnostic-poller.sh /usr/local/bin/',
  'sudo install -m 644 diagnostic-poller/optigate-diagnostic-poller.service /etc/systemd/system/',
  'sudo systemctl daemon-reload && sudo systemctl enable --now optigate-diagnostic-poller',
];

export function PollerCard({ poller }: { poller: HealthView['diagnostic_poller'] }) {
  const { t } = useTranslation('health');
  const zone = useHouseholdZone();
  const heartbeat = formatTimestamp(poller.last_heartbeat, zone, { seconds: true });
  return (
    <SectionCard title={<CardTitle title={t('poller.title')} subtitle={t('poller.subtitle')} />}>
      {poller.state === 'running' && (
        <>
          <BadgeLine tone="allowed" label={t('poller.running')}>
            {t('poller.running_text', { at: heartbeat })}
            {poller.interface && (
              <Trans
                t={t}
                i18nKey="poller.watching"
                values={{ interface: poller.interface }}
                components={RICH}
              />
            )}
            .
          </BadgeLine>
          <Hint>
            <Trans t={t} i18nKey="poller.log_hint" components={RICH} />
          </Hint>
        </>
      )}
      {poller.state === 'stale' && (
        <>
          <BadgeLine tone="blocked" label={t('poller.not_running')}>
            {t('poller.stale_text', { age: formatAge(t, poller.age_seconds) })}
            {poller.last_heartbeat && t('poller.stale_last', { at: heartbeat })}.
          </BadgeLine>
          <Hint>
            <Trans t={t} i18nKey="poller.stale_hint" components={RICH} />
          </Hint>
        </>
      )}
      {poller.state === 'not_installed' && (
        <>
          <BadgeLine tone="pending" label={t('poller.not_installed')} />
          <Hint>
            <Trans t={t} i18nKey="poller.install_hint" components={RICH} />
          </Hint>
          <Commands commands={POLLER_INSTALL} />
        </>
      )}
    </SectionCard>
  );
}

export function DevicePerformanceCard({
  device,
  thresholds,
}: {
  device: HealthView['device_performance'];
  thresholds: HealthView['thresholds'];
}) {
  const { t } = useTranslation('health');
  const zone = useHouseholdZone();
  const checked = formatTimestamp(device.checked_at, zone, { seconds: true });
  let status: ReactNode;
  if (device.state === 'not_installed') {
    status = (
      <BadgeLine tone="pending" label={t('device.not_available')}>
        {t('device.not_available_text')}
      </BadgeLine>
    );
  } else if (device.state === 'stale') {
    status = (
      <BadgeLine tone="blocked" label={t('device.not_updated')}>
        {t('device.not_updated_text')}
        {device.checked_at && t('device.not_updated_last', { at: checked })}
        {t('device.not_updated_end')}
      </BadgeLine>
    );
  } else if (device.state === 'warning') {
    status = (
      <BadgeLine tone="blocked" label={t('device.warnings', { count: device.warnings.length })}>
        {t('device.last_read', { at: checked })}
      </BadgeLine>
    );
  } else {
    status = (
      <BadgeLine tone="allowed" label={t('device.healthy')}>
        {t('device.last_read', { at: checked })}
      </BadgeLine>
    );
  }
  return (
    <SectionCard
      id="devicePerformance"
      title={<CardTitle title={t('device.title')} subtitle={t('device.subtitle')} />}
    >
      {status}
      {device.warnings.length > 0 && (
        <ul style={{ margin: 0 }}>
          {device.warnings.map((w) => (
            <Finding key={w.message} message={w.message} critical={w.critical} />
          ))}
        </ul>
      )}
      {device.rows.length > 0 && (
        <>
          <Table size="small" aria-label={t('device.title')}>
            <TableBody>
              {device.rows.map((r, i) => (
                <TableRow key={`${r.what}-${String(i)}`}>
                  <TableCell component="th" scope="row">
                    {looseT(t, `device.rows.${r.what}`, r.what)}
                  </TableCell>
                  <TableCell>{translateDiagnostic(t, r.value)}</TableCell>
                  <TableCell>
                    {r.warn && <StatusChip tone="blocked" label={t('device.check')} />}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <Hint>
            <Trans
              t={t}
              i18nKey="device.thresholds"
              values={{
                margin: thresholds.temp_warn_margin_c,
                percent: thresholds.disk_warn_percent,
              }}
              components={RICH}
            />
          </Hint>
        </>
      )}
    </SectionCard>
  );
}

const IPV6_INSTALL = [
  'sudo install -m 755 diagnostic-poller/optigate-ipv6-watch.py /usr/local/bin/',
  'sudo install -m 644 diagnostic-poller/optigate-ipv6-watch.service /etc/systemd/system/',
  'sudo systemctl daemon-reload && sudo systemctl enable --now optigate-ipv6-watch',
];

type Ipv6Row = HealthView['ipv6']['rows'][number];

export function Ipv6Card({ ipv6 }: { ipv6: HealthView['ipv6'] }) {
  const { t } = useTranslation('health');
  const zone = useHouseholdZone();
  const iface = ipv6.iface ?? '';
  const live = ipv6.state !== 'stale';
  const columns: Column<Ipv6Row>[] = [
    {
      id: 'source',
      header: t('ipv6.columns.source'),
      cell: (r) => <code>{r.source}</code>,
      sortKind: 'text',
      sortValue: (r) => r.source,
    },
    {
      id: 'mac',
      header: t('ipv6.columns.mac'),
      cell: (r) => r.mac,
      sortKind: 'text',
      sortValue: (r) => r.mac,
    },
    {
      id: 'offers',
      header: t('ipv6.columns.offers'),
      cell: (r) => {
        const text = translateOffers(t, r.offers);
        return r.critical ? <strong>{text}</strong> : text;
      },
      sortKind: 'text',
      sortValue: (r) => r.offers,
    },
    {
      id: 'last_seen',
      header: t('ipv6.columns.last_heard'),
      cell: (r) => <Timestamp value={r.last_seen} seconds />,
      sortKind: 'date',
      sortValue: (r) => r.last_seen,
      nowrap: true,
    },
  ];

  let status: ReactNode;
  if (ipv6.state === 'not_installed') {
    status = (
      <>
        <BadgeLine tone="pending" label={t('ipv6.not_installed')}>
          {t('ipv6.not_installed_text')}
        </BadgeLine>
        <Hint>
          <Trans t={t} i18nKey="ipv6.install_hint" components={RICH} />
        </Hint>
        <Commands commands={IPV6_INSTALL} />
      </>
    );
  } else if (ipv6.state === 'stale') {
    status = (
      <>
        <BadgeLine tone="blocked" label={t('ipv6.not_running')}>
          {t('ipv6.stale_text', { age: formatAge(t, ipv6.age_seconds) })}
          {ipv6.checked_at &&
            t('ipv6.stale_last', { at: formatTimestamp(ipv6.checked_at, zone, { seconds: true }) })}
          .
        </BadgeLine>
        <Hint>
          <Trans t={t} i18nKey="ipv6.stale_hint" components={RICH} />
        </Hint>
      </>
    );
  } else if (ipv6.state === 'exposed') {
    status = (
      <BadgeLine tone="blocked" label={t('ipv6.exposed')}>
        <Trans t={t} i18nKey="ipv6.exposed_text" values={{ iface }} components={RICH} />
      </BadgeLine>
    );
  } else if (ipv6.state === 'notice') {
    status = (
      <BadgeLine tone="pending" label={t('ipv6.notice')}>
        <Trans t={t} i18nKey="ipv6.notice_text" values={{ iface }} components={RICH} />
      </BadgeLine>
    );
  } else {
    status = (
      <BadgeLine tone="allowed" label={t('ipv6.clear')}>
        <Trans t={t} i18nKey="ipv6.clear_text" values={{ iface }} components={RICH} />
        {ipv6.asked?.at && t('ipv6.clear_asked', { at: formatTimestamp(ipv6.asked.at, zone) })}
        {t('ipv6.clear_end')}
      </BadgeLine>
    );
  }

  return (
    <SectionCard
      id="ipv6Watch"
      title={<CardTitle title={t('ipv6.title')} subtitle={t('ipv6.subtitle')} />}
    >
      {status}
      {live && ipv6.findings.length > 0 && (
        <ul style={{ margin: 0 }}>
          {ipv6.findings.map((f) => (
            <Finding key={f.message} message={f.message} critical={f.critical} />
          ))}
        </ul>
      )}
      {ipv6.state === 'exposed' && (
        <Hint>
          <Trans t={t} i18nKey="ipv6.close_it" components={RICH} />
        </Hint>
      )}
      {live && ipv6.rows.length > 0 && (
        <DataTable
          tableId="ipv6WatchTable"
          ariaLabel={t('ipv6.title')}
          columns={columns}
          rows={ipv6.rows}
          getRowId={(r) => r.source}
          emptyText=""
        />
      )}
      {live && ipv6.asked && !ipv6.asked.ok && (
        <Hint>{t('ipv6.ask_failed', { result: ipv6.asked.result })}</Hint>
      )}
      {(ipv6.state === 'clear' || ipv6.state === 'notice' || ipv6.state === 'exposed') && (
        <Hint>
          <Trans t={t} i18nKey="ipv6.why" components={RICH} />
        </Hint>
      )}
    </SectionCard>
  );
}

type TuningCheck = HealthView['host_tuning']['checks'][number];

const TUNING_REAPPLY = [
  'sudo systemctl restart optigate-nic-tuning.service',
  'sudo sysctl -w net.netfilter.nf_conntrack_tcp_be_liberal=1 net.netfilter.nf_conntrack_checksum=0',
];

export function HostTuningCard({ tuning }: { tuning: HealthView['host_tuning'] }) {
  const { t } = useTranslation('health');
  const zone = useHouseholdZone();
  const checked = formatTimestamp(tuning.checked_at, zone, { seconds: true });
  const count = tuning.checks.length;
  const columns: Column<TuningCheck>[] = [
    {
      id: 'name',
      header: t('tuning.columns.setting'),
      cell: (c) => <code>{c.name}</code>,
      sortKind: 'text',
      sortValue: (c) => c.name,
    },
    {
      id: 'expected',
      header: t('tuning.columns.expected'),
      cell: (c) => c.expected,
      sortKind: 'text',
      sortValue: (c) => c.expected,
    },
    {
      id: 'actual',
      header: t('tuning.columns.actual'),
      cell: (c) => c.actual,
      sortKind: 'text',
      sortValue: (c) => c.actual,
    },
    {
      id: 'result',
      header: t('tuning.columns.result'),
      cell: (c) =>
        c.ok ? (
          <StatusChip tone="allowed" label={t('tuning.check_ok')} />
        ) : (
          <>
            <StatusChip tone="blocked" label={t('tuning.check_wrong')} />{' '}
            {c.effect && translateDiagnostic(t, c.effect)}
          </>
        ),
    },
  ];

  let status: ReactNode;
  if (tuning.state === 'ok') {
    status = (
      <BadgeLine tone="allowed" label={t('tuning.ok')}>
        {t('tuning.ok_text', { count, at: checked })}
      </BadgeLine>
    );
  } else if (tuning.state === 'drift') {
    status = (
      <BadgeLine tone="blocked" label={t('tuning.drift', { count: tuning.bad_count })}>
        {t('tuning.drift_text', { count, at: checked })}
      </BadgeLine>
    );
  } else if (tuning.state === 'stale') {
    status = (
      <BadgeLine tone="blocked" label={t('tuning.stale')}>
        {t('tuning.stale_text')}
      </BadgeLine>
    );
  } else {
    status = (
      <BadgeLine tone="pending" label={t('tuning.not_available')}>
        {t('tuning.not_available_text')}
      </BadgeLine>
    );
  }

  return (
    <SectionCard title={t('tuning.title')}>
      <Hint>{t('tuning.about')}</Hint>
      {status}
      {count > 0 && (
        <DataTable
          tableId="hostTuningTable"
          ariaLabel={t('tuning.title')}
          columns={columns}
          rows={tuning.checks}
          getRowId={(c) => c.name}
          emptyText=""
        />
      )}
      {tuning.state === 'drift' && (
        <>
          <Hint>
            <Trans t={t} i18nKey="tuning.reapply" components={RICH} />
          </Hint>
          <Commands commands={TUNING_REAPPLY} />
        </>
      )}
    </SectionCard>
  );
}
