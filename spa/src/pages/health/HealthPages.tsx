import Alert from '@mui/material/Alert';
import AlertTitle from '@mui/material/AlertTitle';
import Card from '@mui/material/Card';
import CardContent from '@mui/material/CardContent';
import Grid from '@mui/material/Grid';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { Fragment, type ReactNode, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router';

import {
  type AreaKey,
  type AreaStatus,
  type HealthView,
  type Tone,
  useHealthQuery,
} from '@/api/endpoints/health';
import { AppLink } from '@/components/AppLink';
import { StatusChip, type StatusTone } from '@/components/badges';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';

import { DnsPinningCard } from './DnsPinningCard';
import { areaStatus, detailsPath } from './healthSummary';
import {
  ArpStallsCard,
  DevicePerformanceCard,
  HostTuningCard,
  Ipv6Card,
  PollerCard,
} from './HostCards';
import { InterceptionNotRunningCard, SubsystemCards } from './InterceptionCards';
import { NicCard } from './NicCard';
import { ReportLogCard } from './ReportLogCard';

// The state keys are built from data (area + state), so the typed t()
// can't check them; HealthOverview.test.tsx checks every one exists.
type LooseT = (key: string, options: Record<string, unknown>) => string;

const CHIP: Record<Tone, StatusTone> = {
  ok: 'allowed',
  warn: 'pending',
  bad: 'blocked',
  off: 'neutral',
};

/** The one-line reason for a part's status ("Filtering has failed open…"). */
function useStateText() {
  const { t } = useTranslation('health');
  return (a: AreaStatus) =>
    (t as unknown as LooseT)(`overview.states.${a.area}.${a.state}`, {
      ...a.params,
      count: a.count,
    });
}

/** Problems first, as links to the card that explains each. */
function ProblemList({ areas }: { areas: AreaStatus[] }) {
  const { t } = useTranslation('health');
  return (
    <>
      {areas.map((a, index) => (
        <Fragment key={a.area}>
          {index > 0 && ', '}
          <AppLink to={detailsPath(a)}>{t(`overview.areas.${a.area}`)}</AppLink>
        </Fragment>
      ))}
    </>
  );
}

/** Health → Overview: one plain-language line per part of the box, each
 *  linking to its card. Refreshes every 15 s. */
export function HealthOverviewPage() {
  const { t } = useTranslation('health');
  const query = useHealthQuery();
  return (
    <QueryState query={query}>
      {(view) => {
        const bad = view.summary.filter((a) => a.tone === 'bad');
        const warn = view.summary.filter((a) => a.tone === 'warn');
        return (
          <>
            <Alert
              severity={bad.length ? 'error' : warn.length ? 'warning' : 'success'}
              sx={{ mb: 2 }}
            >
              {bad.length || warn.length ? (
                <>
                  <AlertTitle>
                    {bad.length
                      ? t('overview.bad', { count: bad.length })
                      : t('overview.warn', { count: warn.length })}
                  </AlertTitle>
                  {bad.length > 0 && (
                    <div>
                      {t('overview.needs_fixing')} <ProblemList areas={bad} />
                    </div>
                  )}
                  {warn.length > 0 && (
                    <div>
                      {t('overview.worth_a_look')} <ProblemList areas={warn} />
                    </div>
                  )}
                </>
              ) : (
                t('overview.ok')
              )}
            </Alert>
            <Grid container spacing={2} sx={{ mb: 2 }}>
              {view.summary.map((a) => (
                <Grid key={a.area} size={{ xs: 12, sm: 6, lg: 4 }}>
                  <AreaTile status={a} />
                </Grid>
              ))}
            </Grid>
            <Hint>{t('refreshing')}</Hint>
          </>
        );
      }}
    </QueryState>
  );
}

function AffectedList({ items }: { items: string[] }) {
  const { t } = useTranslation('health');
  if (!items.length) return null;
  return (
    <Typography variant="body2" component="div">
      {t('overview.affected')}{' '}
      {items.map((item, index) => (
        <Fragment key={item}>
          {index > 0 && ', '}
          <code>{item}</code>
        </Fragment>
      ))}
    </Typography>
  );
}

function AreaTile({ status }: { status: AreaStatus }) {
  const { t } = useTranslation('health');
  const stateText = useStateText();
  const toneLabel =
    status.tone === 'ok'
      ? t('overview.tone.ok')
      : status.tone === 'warn'
        ? t('overview.tone.warn')
        : status.tone === 'bad'
          ? t('overview.tone.bad')
          : t('overview.tone.off');
  return (
    <Card
      component="section"
      aria-label={t(`overview.areas.${status.area}`)}
      sx={{ height: '100%' }}
    >
      <CardContent>
        <Stack spacing={1}>
          <Stack
            direction="row"
            spacing={1}
            sx={{ alignItems: 'center', justifyContent: 'space-between' }}
          >
            <Typography component="h2" variant="subtitle1" sx={{ fontWeight: 600 }}>
              {t(`overview.areas.${status.area}`)}
            </Typography>
            <StatusChip tone={CHIP[status.tone]} label={toneLabel} />
          </Stack>
          <Typography variant="body2" color="text.secondary">
            {stateText(status)}
          </Typography>
          {status.tone !== 'ok' && <AffectedList items={status.items} />}
          <div>
            <AppLink to={detailsPath(status)} variant="body2">
              {t('overview.see_details')}
            </AppLink>
          </div>
        </Stack>
      </CardContent>
    </Card>
  );
}

/** A detail card with its anchor (the Overview links here) and, when that
 *  part isn't OK, a note above it saying what's wrong and what's affected. */
function AreaSection({
  view,
  area,
  anchor,
  children,
}: {
  view: HealthView;
  area: AreaKey;
  anchor: string;
  children: ReactNode;
}) {
  const { t } = useTranslation('health');
  const stateText = useStateText();
  const status = areaStatus(view, area);
  const problem = status && (status.tone === 'bad' || status.tone === 'warn') ? status : null;
  return (
    <section id={anchor} aria-label={t(`overview.areas.${area}`)} style={{ scrollMarginTop: 80 }}>
      {problem && (
        <Alert severity={problem.tone === 'bad' ? 'error' : 'warning'} sx={{ mb: 1 }}>
          <AlertTitle>{t(`overview.areas.${area}`)}</AlertTitle>
          {stateText(problem)}
          <AffectedList items={problem.items} />
        </Alert>
      )}
      {children}
    </section>
  );
}

/** Jumps to the card the Overview linked to, once the data has loaded. */
function useScrollToHash(loaded: boolean) {
  const { hash } = useLocation();
  useEffect(() => {
    if (!loaded || !hash) return;
    document.getElementById(hash.slice(1))?.scrollIntoView({ block: 'start' });
  }, [loaded, hash]);
}

/** Health → Interception: the filtering layer, DNS pinning, ARP stalls. */
export function HealthInterceptionPage() {
  const { t } = useTranslation('health');
  const query = useHealthQuery();
  useScrollToHash(query.isSuccess);
  return (
    <QueryState query={query}>
      {(view) => (
        <>
          <AreaSection view={view} area="filtering" anchor="interception">
            {view.interception ? (
              <SubsystemCards interception={view.interception} view={view} />
            ) : (
              <InterceptionNotRunningCard />
            )}
          </AreaSection>
          <AreaSection view={view} area="dns_pinning" anchor="dns-pinning">
            <DnsPinningCard pin={view.dns_pinning} />
          </AreaSection>
          <AreaSection view={view} area="arp_stalls" anchor="arp-stalls">
            <ArpStallsCard arp={view.arp_stalls} />
          </AreaSection>
          <AreaSection view={view} area="report_log" anchor="report-log">
            <ReportLogCard log={view.report_log} />
          </AreaSection>
          <Hint>{t('refreshing')}</Hint>
        </>
      )}
    </QueryState>
  );
}

/** Health → Host & network: the box itself (network card, diagnostic
 *  poller, performance, IPv6, kernel tuning). */
export function HealthHostPage() {
  const { t } = useTranslation('health');
  const query = useHealthQuery();
  useScrollToHash(query.isSuccess);
  return (
    <QueryState query={query}>
      {(view) => (
        <>
          <AreaSection view={view} area="nic" anchor="nic">
            <NicCard nic={view.nic} />
          </AreaSection>
          <AreaSection view={view} area="poller" anchor="poller">
            <PollerCard poller={view.diagnostic_poller} />
          </AreaSection>
          <AreaSection view={view} area="device" anchor="device">
            <DevicePerformanceCard device={view.device_performance} thresholds={view.thresholds} />
          </AreaSection>
          <AreaSection view={view} area="ipv6" anchor="ipv6">
            <Ipv6Card ipv6={view.ipv6} />
          </AreaSection>
          <AreaSection view={view} area="tuning" anchor="tuning">
            <HostTuningCard tuning={view.host_tuning} />
          </AreaSection>
          <Hint>{t('refreshing')}</Hint>
        </>
      )}
    </QueryState>
  );
}
