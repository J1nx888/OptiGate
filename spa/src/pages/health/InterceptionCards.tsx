import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import type { ReactNode } from 'react';
import { Trans, useTranslation } from 'react-i18next';

import type {
  BadgeClass,
  HealthInterceptionView,
  Interception,
  Subsystem,
} from '@/api/endpoints/health';
import { StatusChip, type StatusTone } from '@/components/badges';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { translateDiagnostic } from '@/i18n/translateDiagnostic';

import { CardTitle } from './CardTitle';
import { CommandLine } from './CommandLine';
import { RICH } from './richText';

const BADGE_TONE: Record<BadgeClass, StatusTone> = {
  allowed: 'allowed',
  blocked: 'blocked',
  pending: 'pending',
  'mode-trusted': 'neutral',
};

type Kind = 'controller' | 'nftables' | 'sni_router';

/** The badge + "last healthy" line every subsystem card starts with. */
function StatusLine({ subsystem }: { subsystem: Subsystem }) {
  const { t } = useTranslation('health');
  return (
    <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
      <StatusChip
        tone={BADGE_TONE[subsystem.badge]}
        label={subsystem.stale ? t('stale') : t(`mode.${subsystem.mode}`)}
      />
      {subsystem.last_healthy_at && (
        <Typography component="span">
          — {t('last_healthy')} <Timestamp value={subsystem.last_healthy_at} />
        </Typography>
      )}
    </Stack>
  );
}

type FailOpenText = `${Kind}.fail_open` | `controller.fail_open_${'last_rules' | 'unknown'}`;

/** Says the same as the overview's filtering row (services/health.py, CONTROLLER_FAILED). */
function controllerFailOpen(stillIntercepting: boolean | null): FailOpenText {
  if (stillIntercepting === null) return 'controller.fail_open_unknown';
  return stillIntercepting ? 'controller.fail_open_last_rules' : 'controller.fail_open';
}

/** The fail-open / stale / never-healthy variant (classic HEALTH_BODY). */
function Variant({
  kind,
  subsystem,
  reason,
  staleAfterSeconds,
  failOpen = `${kind}.fail_open`,
}: {
  kind: Kind;
  subsystem: Subsystem;
  reason: string | null;
  staleAfterSeconds: number;
  failOpen?: FailOpenText;
}) {
  const { t } = useTranslation('health');
  const shown = reason ? translateDiagnostic(t, reason) : t('unknown');
  if (subsystem.mode === 'fail_open') {
    return (
      <Hint>
        <Trans t={t} i18nKey={failOpen} values={{ reason: shown }} components={RICH} />
      </Hint>
    );
  }
  if (subsystem.stale) {
    return (
      <Hint>
        <Trans
          t={t}
          i18nKey={`${kind}.stale`}
          values={{ seconds: staleAfterSeconds, mode: subsystem.mode }}
          components={RICH}
        />
      </Hint>
    );
  }
  if (!subsystem.last_healthy_at) {
    return (
      <Hint>
        <Trans t={t} i18nKey={`${kind}.never_healthy`} components={RICH} />
      </Hint>
    );
  }
  return null;
}

function Toggle({ up, command, turnedOff }: { up: boolean; command: string; turnedOff: boolean }) {
  const { t } = useTranslation('health');
  // Turned off from the dashboard (internal #142): the containers still run, so
  // the compose command would be wrong; the switch card turns it back on.
  if (turnedOff) return <Hint>{t('switch.toggle')}</Hint>;
  return (
    <div>
      <Hint>{up ? t('toggle.running') : t('toggle.off')}</Hint>
      <CommandLine command={command} />
    </div>
  );
}

export function InterceptionNotRunningCard() {
  const { t } = useTranslation('health');
  return (
    <SectionCard title={t('not_running.title')}>
      <Hint>
        <Trans t={t} i18nKey="not_running.body" components={RICH} />
      </Hint>
    </SectionCard>
  );
}

export function SubsystemCards({
  interception,
  view,
}: {
  interception: Interception;
  view: HealthInterceptionView;
}) {
  const { t } = useTranslation('health');
  const { controller, nftables, sni_router: sni } = interception;
  const extras = view.sni_router_extras;
  const stale = view.stale_after_seconds;

  let nftProblem: ReactNode = null;
  if (
    nftables.mode !== 'fail_open' &&
    !nftables.stale &&
    nftables.last_healthy_at &&
    nftables.fail_reason
  ) {
    nftProblem = (
      <Hint>
        <Trans
          t={t}
          i18nKey="nftables.running_with_problem"
          values={{ reason: translateDiagnostic(t, nftables.fail_reason) }}
          components={RICH}
        />
      </Hint>
    );
  }

  return (
    <>
      <SectionCard
        title={<CardTitle title={t('controller.title')} subtitle={t('controller.subtitle')} />}
      >
        <StatusLine subsystem={controller} />
        <Variant
          kind="controller"
          subsystem={controller}
          reason={controller.fail_open_reason}
          staleAfterSeconds={stale}
          failOpen={controllerFailOpen(controller.still_intercepting)}
        />
        {controller.mode !== 'fail_open' && !controller.stale && controller.last_healthy_at && (
          <Hint>{t('controller.generation', { generation: controller.applied_generation })}</Hint>
        )}
        <Toggle
          up={controller.up}
          command={controller.toggle_command}
          turnedOff={view.interception_off !== null}
        />
      </SectionCard>

      <SectionCard
        title={<CardTitle title={t('nftables.title')} subtitle={t('nftables.subtitle')} />}
      >
        <StatusLine subsystem={nftables} />
        <Variant
          kind="nftables"
          subsystem={nftables}
          reason={nftables.fail_reason}
          staleAfterSeconds={stale}
        />
        {nftProblem}
        <Toggle
          up={nftables.up}
          command={nftables.toggle_command}
          turnedOff={view.interception_off !== null}
        />
      </SectionCard>

      <SectionCard
        title={<CardTitle title={t('sni_router.title')} subtitle={t('sni_router.subtitle')} />}
      >
        <StatusLine subsystem={sni} />
        {sni.left_out_rules && (
          <Hint>
            <Trans
              t={t}
              i18nKey="sni_router.left_out_rules"
              values={{ problem: translateDiagnostic(t, sni.left_out_rules) }}
              components={RICH}
            />
          </Hint>
        )}
        {sni.relay_problem && (
          <Hint>
            <Trans
              t={t}
              i18nKey="sni_router.relay_problem"
              values={{ problem: translateDiagnostic(t, sni.relay_problem) }}
              components={RICH}
            />
          </Hint>
        )}
        <Variant
          kind="sni_router"
          subsystem={sni}
          reason={sni.fail_reason}
          staleAfterSeconds={view.sni_router_stale_after_seconds}
        />
        <Hint>
          <Trans t={t} i18nKey="sni_router.about" components={RICH} />
        </Hint>
        {extras.live_stats && (
          <Hint>
            <Trans
              t={t}
              i18nKey="sni_router.live_stats"
              values={{
                squid: extras.live_stats.squid_backend,
                direct: extras.live_stats.direct_backend,
              }}
              components={RICH}
            />
          </Hint>
        )}
        <div>
          <Button
            variant="outlined"
            size="small"
            href={extras.stats_url}
            target="_blank"
            rel="noopener noreferrer"
          >
            {t('sni_router.open_stats')}
          </Button>
          <Hint sx={{ mt: 1 }}>
            <Trans t={t} i18nKey="sni_router.stats_hint" components={RICH} />
          </Hint>
        </div>
      </SectionCard>
    </>
  );
}
