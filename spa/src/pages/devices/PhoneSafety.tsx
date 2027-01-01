import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { Trans, useTranslation } from 'react-i18next';

import {
  AWAY_INVALIDATE,
  awayApi,
  type SafetyCategory,
  type SafetyModel,
  type SafetyRead,
  type SafetyReason,
  type SafetyState,
  SETUP_GUIDE_FIX,
  type SetupWaiting,
} from '@/api/endpoints/awayFromHome';
import type { SafetyCheckerState } from '@/api/endpoints/health';
import { AppLink } from '@/components/AppLink';
import { Hint } from '@/components/SectionCard';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { HandledSafetyAlerts } from './PhoneSafetyAlerts';
import { SafetyCategories } from './SafetyCategories';
import { SafetySearchPush } from './SafetySearchPush';

/** In a phone's report once it reads words (step 3c): having the models isn't enough. */
const READS_WORDS = 'ocr';

/** What only a computer can give back: the setup kit, during a USB debugging hour. */
const NEEDS_COMPUTER: ReadonlySet<SafetyReason> = new Set<SafetyReason>([
  'no_all_files',
  'no_screen',
  'no_notifications',
]);

/** What the phone reported at its last check-in, or null before its first. */
export interface SafetyReport {
  /** null from an app that doesn't know safety scanning yet, or from a phone not unlocked since it restarted. */
  state: SafetyState | null;
  reasons: SafetyReason[];
  /** null before the phone's first unlock, or from an app before it. */
  found: SafetyFound | null;
  /** Empty from an app before slice 2c, or while scanning is off. */
  models: SafetyModel[];
  /** The 60-day setup scan; null from an app before slice 3e. */
  setup?: SetupScan | null;
  /** What each reader of texts and searches read (internal #535); empty from an app before it. */
  reads?: SafetyRead[];
  /** Alerts held up on the phone for a while; null without any. */
  unsent?: UnsentAlerts | null;
}

/** Safety alerts the phone made that haven't reached this box (internal #819). */
export interface UnsentAlerts {
  count: number;
  sinceMs: number;
}

/** What was on the phone when scanning was turned on, from the last 60 days: counts only. */
export interface SetupScan {
  total: number;
  left: number;
  /** Null while it runs, or once it's done. */
  waiting: SetupWaiting | null;
}

/** What the phone found since scanning was turned on: counts only. */
export interface SafetyFound {
  waiting: number;
  /** When the oldest waiting one was found, epoch ms; null when none waits. */
  oldestFoundMs: number | null;
  vanished: number;
  /** Photos checked, never what a check decided; 0 from an app before slice 2d. */
  checked: number;
}

/** What isn't checked while the box's own checker is stopped or left out. */
function NoChecker({ state }: { state: Exclude<SafetyCheckerState, 'running'> }) {
  return (
    <Alert severity="info">
      <Trans
        ns="away"
        i18nKey={`safety.checker.${state}`}
        components={{ health: <AppLink to="/system?tab=health#safety-checker" /> }}
      />
    </Alert>
  );
}

/** Safety scanning on a managed phone (internal #534, the internal design notes).
 *  Turned on and off at home only; the phone hears within seconds over its
 *  held connection, and says at each check-in how scanning stands, so a
 *  grant that failed shows here, and how each model stands. Results stay
 *  on the phone for now. */
export function PhoneSafetySection({
  deviceId,
  name,
  scanning,
  categories = [],
  pushSearches,
  checker = 'running',
  report,
  remote,
}: {
  deviceId: number;
  name: string;
  /** Whether a parent has it on. */
  scanning: boolean;
  /** Empty from a box before them. */
  categories?: SafetyCategory[];
  /** Whether its search alerts push; undefined from a box before them. */
  pushSearches?: boolean;
  checker?: SafetyCheckerState;
  report: SafetyReport | null;
  remote: boolean;
}) {
  const { t } = useTranslation('away');
  const confirm = useConfirm();
  const setSafety = useActionMutation({
    mutationFn: awayApi.setSafety,
    invalidate: AWAY_INVALIDATE,
  });
  const busy = setSafety.isPending || remote;

  const turnOn = async () => {
    const ok = await confirm({
      title: t('safety.on_confirm.title', { name }),
      body: t('safety.on_confirm.body'),
      confirmLabel: t('safety.turn_on'),
    });
    if (ok) setSafety.mutate({ deviceId, scanning: true });
  };

  return (
    <Stack spacing={1}>
      <Typography variant="subtitle1" component="h3">
        {t('safety.title')}
      </Typography>
      <Hint>{t(scanning ? 'safety.on' : 'safety.off')}</Hint>
      {report && <PhoneSaid scanning={scanning} report={report} />}
      {scanning && checker !== 'running' && <NoChecker state={checker} />}
      {report?.unsent && <PhoneUnsent unsent={report.unsent} />}
      {scanning && report?.found && <PhoneFound found={report.found} />}
      {scanning && report?.setup && <PhoneSetupScan setup={report.setup} />}
      {scanning && report?.reads && report.reads.length > 0 && <PhoneReads reads={report.reads} />}
      {scanning && report && report.models.length > 0 && <PhoneModels models={report.models} />}
      <HandledSafetyAlerts deviceId={deviceId} />
      {scanning && categories.length > 0 && (
        <SafetyCategories
          deviceId={deviceId}
          categories={categories}
          readsWords={report?.models.some(({ model }) => model === READS_WORDS) ?? false}
          remote={remote}
        />
      )}
      {scanning && pushSearches !== undefined && (
        <SafetySearchPush deviceId={deviceId} push={pushSearches} remote={remote} />
      )}
      <Box>
        {scanning ? (
          <Button
            variant="outlined"
            disabled={busy}
            onClick={() => {
              setSafety.mutate({ deviceId, scanning: false });
            }}
          >
            {t('safety.turn_off')}
          </Button>
        ) : (
          <Button variant="outlined" disabled={busy} onClick={() => void turnOn()}>
            {t('safety.turn_on')}
          </Button>
        )}
      </Box>
    </Stack>
  );
}

/** Shown with scanning off too: what was found before still has to arrive. */
function PhoneUnsent({ unsent }: { unsent: UnsentAlerts }) {
  const { t } = useTranslation('away');
  const zone = useHouseholdZone();
  return (
    <Alert severity="warning">
      {t('safety.unsent', {
        count: unsent.count,
        since: formatTimestamp(new Date(unsent.sinceMs).toISOString(), zone),
      })}
    </Alert>
  );
}

/** The photos checked so far, those still waiting, and those gone before their check. */
function PhoneFound({ found }: { found: SafetyFound }) {
  const { t } = useTranslation('away');
  const zone = useHouseholdZone();
  const checked =
    found.checked > 0 ? `${t('safety.found.checked', { count: found.checked })} ` : '';
  return (
    <Hint>
      {checked}
      {found.oldestFoundMs !== null
        ? t('safety.found.waiting', {
            count: found.waiting,
            since: formatTimestamp(new Date(found.oldestFoundMs).toISOString(), zone),
          })
        : found.checked > 0
          ? t('safety.found.none_waiting')
          : t('safety.found.none')}{' '}
      {found.vanished > 0 && t('safety.found.vanished', { count: found.vanished })}
    </Hint>
  );
}

/** What each reader of texts and searches read: one at 0 while the others count may be blind on this phone. */
function PhoneReads({ reads }: { reads: SafetyRead[] }) {
  const { t } = useTranslation('away');
  const zone = useHouseholdZone();
  return (
    <Box>
      <Hint>{t('safety.reads.intro')}</Hint>
      <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
        {reads.map(({ reader, count, last_ms }) => {
          const name = t(`safety.reads.name.${reader}`);
          return (
            <Typography component="li" variant="body2" color="text.secondary" key={reader}>
              {last_ms === null
                ? t('safety.reads.none', { name })
                : t('safety.reads.count', {
                    name,
                    count,
                    last: formatTimestamp(new Date(last_ms).toISOString(), zone),
                  })}
            </Typography>
          );
        })}
      </Box>
    </Box>
  );
}

/** How far the 60-day setup scan is, and why it waits. */
function PhoneSetupScan({ setup }: { setup: SetupScan }) {
  const { t } = useTranslation('away');
  if (setup.total === 0) {
    return <Hint>{t('safety.setup.none')}</Hint>;
  }
  if (setup.left === 0) {
    return <Hint>{t('safety.setup.done', { count: setup.total })}</Hint>;
  }
  return (
    <Hint>
      {t('safety.setup.left', { count: setup.total, left: setup.left })}{' '}
      {t(`safety.setup.${setup.waiting ?? 'running'}`)}
    </Hint>
  );
}

/** Each model on the phone: ready, being checked, downloading from the box, or failed and why. */
function PhoneModels({ models }: { models: SafetyModel[] }) {
  const { t } = useTranslation('away');
  return (
    <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
      {models.map((model) => {
        const name = t(`safety.models.name.${model.model}`, { defaultValue: model.model });
        return (
          <Typography component="li" variant="body2" color="text.secondary" key={model.model}>
            {model.state === 'downloading'
              ? t('safety.models.downloading', {
                  name,
                  received: megabytes(model.received ?? 0),
                  size: megabytes(model.size ?? 0),
                })
              : model.state === 'failed'
                ? t('safety.models.failed', {
                    name,
                    reason: t(`safety.models.reason.${model.reason ?? 'unloadable'}`),
                  })
                : t(`safety.models.${model.state}`, { name })}
          </Typography>
        );
      })}
    </Box>
  );
}

const BYTES_PER_MEGABYTE = 1024 * 1024;

function megabytes(bytes: number): number {
  return Math.round(bytes / BYTES_PER_MEGABYTE);
}

/** How scanning stands on the phone, against what a parent set. */
function PhoneSaid({ scanning, report }: { scanning: boolean; report: SafetyReport }) {
  const { t } = useTranslation('away');
  const { state, reasons } = report;

  if (state === null) {
    return <Hint>{t('safety.old_app')}</Hint>;
  }
  if (!scanning) {
    return state === 'off' ? null : <Hint>{t('safety.not_yet_off')}</Hint>;
  }

  switch (state) {
    case 'off':
      return <Hint>{t('safety.not_yet_on')}</Hint>;
    case 'no_permission':
      return <Alert severity="error">{t('safety.state.no_permission')}</Alert>;
    case 'degraded':
      return (
        <Alert severity="warning">
          {t('safety.state.degraded')}
          <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
            {reasons.map((reason) => (
              <li key={reason}>{t(`safety.reason.${reason}`)}</li>
            ))}
          </Box>
          {reasons.some((reason) => NEEDS_COMPUTER.has(reason)) && (
            <AppLink to={SETUP_GUIDE_FIX}>{t('kit.how_to_fix')}</AppLink>
          )}
        </Alert>
      );
    default:
      return <Hint>{t(`safety.state.${state}`)}</Hint>;
  }
}
