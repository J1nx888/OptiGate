import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { Trans, useTranslation } from 'react-i18next';

import { healthKeys, type Nic, type NicLive, resetNicBaseline } from '@/api/endpoints/health';
import { StatusChip } from '@/components/badges';
import { Hint, SectionCard } from '@/components/SectionCard';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useActionMutation } from '@/hooks/useActionMutation';

import { CardTitle } from './CardTitle';
import { NicLiveSection } from './NicLiveSection';
import { RICH } from './richText';

/** "0.02%", "1.2%": two significant figures, as the server words it
 *  (services/health.format_loss_rate). */
function formatRate(rate: number): string {
  const percent = rate * 100;
  if (percent > 0 && percent < 0.01) return '<0.01%';
  return `${String(Number(percent.toPrecision(2)))}%`;
}

/** NIC load balancing: RPS state, hardware drop counters, and the
 *  "since you reset them" baseline (software-only, never the real NIC). */
export function NicCard({
  nic,
  live,
  collectorRunning,
}: {
  nic: Nic;
  live: NicLive;
  collectorRunning: boolean;
}) {
  const { t } = useTranslation('health');
  const zone = useHouseholdZone();
  const reset = useActionMutation({
    mutationFn: resetNicBaseline,
    invalidate: [healthKeys.view],
  });
  const title = <CardTitle title={t('nic.title')} subtitle={t('nic.subtitle')} />;

  if (!nic.available) {
    return (
      <SectionCard title={title}>
        <Hint>
          <Trans t={t} i18nKey="nic.unavailable" components={RICH} />
        </Hint>
      </SectionCard>
    );
  }

  const missedSince = nic.rx_missed_errors_since_baseline ?? 0;
  const droppedSince = nic.rx_dropped_since_baseline ?? 0;
  const loss = nic.loss;
  const lossRate = loss?.rate ?? null;

  return (
    <SectionCard title={title}>
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
        <Typography component="span">
          <Trans
            t={t}
            i18nKey="nic.interface"
            values={{ interface: nic.interface }}
            components={RICH}
          />
        </Typography>
        <StatusChip
          tone={nic.rps_enabled ? 'allowed' : 'pending'}
          label={nic.rps_enabled ? t('nic.rps_on') : t('nic.rps_off')}
        />
      </Stack>
      {!nic.rps_enabled && (
        <Hint>
          <Trans t={t} i18nKey="nic.rps_hint" components={RICH} />
        </Hint>
      )}
      <Hint>
        <Trans
          t={t}
          i18nKey="nic.lifetime"
          values={{ missed: nic.rx_missed_errors ?? 0, dropped: nic.rx_dropped ?? 0 }}
          components={RICH}
        />
      </Hint>
      {nic.baseline_set_at ? (
        <>
          <Typography>
            <Trans
              t={t}
              i18nKey="nic.since"
              values={{
                at: formatTimestamp(nic.baseline_set_at, zone),
                missed: missedSince,
                dropped: droppedSince,
              }}
              components={RICH}
            />
          </Typography>
          {nic.counters_reset_since_baseline && <Hint>{t('nic.counters_reset')}</Hint>}
        </>
      ) : (
        <Hint>
          {nic.interface_changed_since_baseline ? t('nic.interface_changed') : t('nic.no_baseline')}
        </Hint>
      )}
      {loss && lossRate !== null && (
        <Typography>
          <Trans
            t={t}
            i18nKey={loss.basis === 'since_reset' ? 'nic.rate_since' : 'nic.rate_lifetime'}
            values={{
              rate: formatRate(lossRate),
              lost: loss.lost.toLocaleString(),
              packets: (loss.packets + loss.lost).toLocaleString(),
            }}
            components={RICH}
          />
        </Typography>
      )}
      <Hint>{t('nic.rate_hint')}</Hint>
      <div>
        <Button
          size="small"
          variant="outlined"
          disabled={reset.isPending}
          onClick={() => {
            reset.mutate();
          }}
        >
          {t('nic.reset')}
        </Button>
        <Hint sx={{ mt: 1 }}>{t('nic.reset_hint')}</Hint>
      </div>
      <NicLiveSection live={live} collectorRunning={collectorRunning} />
    </SectionCard>
  );
}
