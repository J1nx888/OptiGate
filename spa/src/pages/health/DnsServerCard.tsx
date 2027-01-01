import Table from '@mui/material/Table';
import TableBody from '@mui/material/TableBody';
import TableCell from '@mui/material/TableCell';
import TableRow from '@mui/material/TableRow';
import { Trans, useTranslation } from 'react-i18next';

import type { DnsCounters, DnsHealth, DnsTechnitium } from '@/api/endpoints/health';
import { AppLink } from '@/components/AppLink';
import type { StatusTone } from '@/components/badges';
import { Hint, SectionCard } from '@/components/SectionCard';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { formatNumber } from '@/i18n/formatNumber';

import { BadgeLine } from './BadgeLine';
import { CardTitle } from './CardTitle';
import { RICH } from './richText';

/** The first 12 hex digits, as the controller's log names a policy. */
const shortVersion = (version: string) => version.slice(0, 12);

function ServerLine({ dns }: { dns: DnsHealth }) {
  const { t } = useTranslation('health');
  if (dns.technitium_reachable === true)
    return (
      <BadgeLine tone="allowed" label={t('dns.server.answering')}>
        {t('dns.server.answering_text')}
      </BadgeLine>
    );
  if (dns.technitium_reachable === false)
    return (
      <BadgeLine tone="blocked" label={t('dns.server.not_answering')}>
        <Trans t={t} i18nKey="dns.server.not_answering_text" components={RICH} />
      </BadgeLine>
    );
  return (
    <BadgeLine tone="neutral" label={t('dns.server.not_checked')}>
      <Trans t={t} i18nKey="dns.server.no_token" components={RICH} />
    </BadgeLine>
  );
}

const SWITCH_TONE: Record<NonNullable<DnsTechnitium['last_switch']>['state'], StatusTone> = {
  switching: 'pending',
  running: 'allowed',
  rolled_back: 'pending',
  failed: 'blocked',
  needs_build: 'pending',
};

/** Which Technitium release runs (Settings → Network chooses it), and how the last switch ended. */
function VersionLine({ technitium }: { technitium: DnsTechnitium }) {
  const { t } = useTranslation('health');
  const zone = useHouseholdZone();
  const unknown = t('unknown');
  const last = technitium.last_switch;
  return (
    <>
      <BadgeLine tone="neutral" label={t('dns.version.label')}>
        {technitium.bundled
          ? t('dns.version.bundled', { version: technitium.version ?? unknown })
          : t('dns.version.selected', {
              version: technitium.version ?? unknown,
              bundled: technitium.bundled_version ?? unknown,
            })}
      </BadgeLine>
      {last && (
        <BadgeLine tone={SWITCH_TONE[last.state]} label={t(`dns.version.states.${last.state}`)}>
          {t('dns.version.last_switch', {
            version: last.version ?? unknown,
            at: formatTimestamp(last.at, zone),
            detail: last.detail,
          })}
        </BadgeLine>
      )}
    </>
  );
}

function PluginLine({ dns, at }: { dns: DnsHealth; at: string }) {
  const { t } = useTranslation('health');
  if (dns.status === 'fresh')
    return (
      <BadgeLine tone="allowed" label={t('dns.plugin.reporting')}>
        {t('dns.plugin.reporting_text', { version: dns.plugin_version ?? t('unknown'), at })}
      </BadgeLine>
    );
  if (dns.status === 'stale')
    return (
      <BadgeLine tone="blocked" label={t('dns.plugin.stopped')}>
        {t('dns.plugin.stopped_text', { at })}
      </BadgeLine>
    );
  return (
    <BadgeLine tone="pending" label={t('dns.plugin.never')}>
      <Trans t={t} i18nKey="dns.plugin.never_text" components={RICH} />
    </BadgeLine>
  );
}

function PolicyLine({ dns }: { dns: DnsHealth }) {
  const { t } = useTranslation('health');
  if (dns.policy_version === null)
    return (
      <BadgeLine
        tone={dns.state === 'not_running' ? 'neutral' : 'blocked'}
        label={t('dns.policy.none')}
      >
        {t('dns.policy.none_text')}
      </BadgeLine>
    );
  const version = shortVersion(dns.policy_version);
  if (dns.policy_applied === false)
    return (
      <BadgeLine tone="pending" label={t('dns.policy.pending')}>
        {t('dns.policy.pending_text', { version })}
      </BadgeLine>
    );
  return (
    <BadgeLine
      tone="allowed"
      label={dns.policy_applied ? t('dns.policy.newest') : t('dns.policy.in_force')}
    >
      {t('dns.policy.in_force_text', { version })}
    </BadgeLine>
  );
}

/** System > Health, DNS server (docs/server/technitium.md, "Health and statistics"):
 *  Technitium, the OptiGate DNS App's own report, the policy in force and
 *  the plugin's counters. The controller's alert comes first: it can be the
 *  only sign of trouble, as nothing else here asks the DNS port itself. */
export function DnsServerCard({ dns }: { dns: DnsHealth }) {
  const { t } = useTranslation('health');
  const zone = useHouseholdZone();
  const counterLabels: Record<keyof DnsCounters, string> = {
    queries: t('dns.counters.queries'),
    blocked: t('dns.counters.blocked'),
    nodata: t('dns.counters.nodata'),
    nxdomain: t('dns.counters.nxdomain'),
    servfail: t('dns.counters.servfail'),
    refused: t('dns.counters.refused'),
    local: t('dns.counters.local'),
    rewritten: t('dns.counters.rewritten'),
    bypassed: t('dns.counters.bypassed'),
    aaaa_filtered: t('dns.counters.aaaa_filtered'),
    rebinding_blocked: t('dns.counters.rebinding_blocked'),
    backup_answered: t('dns.counters.backup_answered'),
    backup_failed: t('dns.counters.backup_failed'),
  };
  const counters = (Object.keys(counterLabels) as (keyof DnsCounters)[]).filter(
    (name) => dns.counters?.[name] !== undefined,
  );
  const started = formatTimestamp(dns.started_at, zone);

  return (
    <SectionCard
      id="dnsServer"
      title={<CardTitle title={t('dns.title')} subtitle={t('dns.subtitle')} />}
    >
      {/* Only the controller clears it, so without one it may be long over. */}
      {dns.alert && dns.state !== 'not_running' && (
        <BadgeLine tone="blocked" label={t('dns.trouble')}>
          {t('dns.trouble_text', {
            message: dns.alert.message,
            at: formatTimestamp(dns.alert.since, zone),
          })}
        </BadgeLine>
      )}
      <ServerLine dns={dns} />
      {dns.technitium && <VersionLine technitium={dns.technitium} />}
      <PluginLine dns={dns} at={formatTimestamp(dns.at, zone)} />
      {dns.status === 'fresh' && <PolicyLine dns={dns} />}
      {dns.state === 'policy_error' && dns.policy_error && (
        <BadgeLine tone="blocked" label={t('dns.policy.refused')}>
          {t('dns.policy.refused_text', { error: dns.policy_error })}
        </BadgeLine>
      )}
      {dns.state === 'not_running' && <Hint>{t('dns.not_running')}</Hint>}
      {dns.skipped_regex_count > 0 && (
        <>
          <Hint>{t('dns.skipped', { count: dns.skipped_regex_count })}</Hint>
          <ul style={{ margin: 0 }}>
            {dns.skipped_regex.map((line) => (
              <li key={line}>
                <code>{line}</code>
              </li>
            ))}
          </ul>
        </>
      )}
      {dns.events_dropped > 0 && (
        <Hint>{t('dns.events_dropped', { count: dns.events_dropped })}</Hint>
      )}
      {counters.length > 0 && (
        <>
          <Hint>{t('dns.counters.title', { at: started })}</Hint>
          <Table size="small" aria-label={t('dns.counters.label')}>
            <TableBody>
              {counters.map((name) => (
                <TableRow key={name}>
                  <TableCell component="th" scope="row">
                    {counterLabels[name]}
                  </TableCell>
                  <TableCell align="right">{formatNumber(dns.counters?.[name] ?? 0)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </>
      )}
      <Hint>
        <Trans
          t={t}
          i18nKey="dns.activity_link"
          components={{ a: <AppLink to="/report#dns-activity" /> }}
        />
      </Hint>
    </SectionCard>
  );
}
