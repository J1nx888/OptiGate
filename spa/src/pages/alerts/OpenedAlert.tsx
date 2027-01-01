import Box from '@mui/material/Box';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

import type { SafetyFindingDetail } from '@/api/endpoints/awayFromHome';
import { formatPlayTime, formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

import { AlertConversation } from './AlertConversation';
import { AlertNextSteps } from './AlertNextSteps';
import { AlertPhoto } from './AlertPhoto';
import { AlertSearches } from './AlertSearches';
import { AlertVideo } from './AlertVideo';
import { AlertWords } from './AlertWords';
import type { PhotoDeletion } from './usePhotoDeletion';

const BYTES_PER_KILOBYTE = 1024;

interface OpenedAlertProps {
  alert: SafetyFindingDetail;
  /** The child's name. */
  name: string;
  deviceId: number;
  /** The phone's label. */
  device: string;
  deletion: PhotoDeletion;
}

/** One alert in full: what was found, and what a parent could do. A
 *  sexual-path alert shows a blank placeholder, never a picture. */
export function OpenedAlert(props: OpenedAlertProps) {
  const { alert, name } = props;

  return (
    <>
      <AlertBody {...props} />
      <AlertWords record={alert.record} />
      <Facts alert={alert} />
      <AlertNextSteps alert={alert} name={name} />
    </>
  );
}

/** What a parent reads for each kind; only one flagged for something else can have a picture. */
function AlertBody({ alert, name, deviceId, device, deletion }: OpenedAlertProps) {
  const { t } = useTranslation('away');
  if (alert.kind === 'sexual_path') {
    return (
      <Stack spacing={1.5}>
        <Typography variant="body2">{t('safety.alerts.sexual.not_copied', { name })}</Typography>
        {alert.record.one_model && (
          <Typography variant="body2">{t('safety.alerts.sexual.one_model', { name })}</Typography>
        )}
        <Box
          role="img"
          aria-label={t('safety.alerts.sexual.placeholder')}
          sx={{
            height: 120,
            bgcolor: 'action.hover',
            borderRadius: 1,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          <Typography variant="body2" color="text.secondary">
            {t('safety.alerts.sexual.placeholder')}
          </Typography>
        </Box>
      </Stack>
    );
  }
  if (alert.kind === 'deleted_unscanned') {
    return <Typography variant="body2">{t('safety.alerts.deleted.text')}</Typography>;
  }
  if (alert.kind === 'queue_expired') {
    return <Typography variant="body2">{t('safety.alerts.expired.text')}</Typography>;
  }
  if (alert.kind !== 'other_flag') return null;
  if (alert.record.message) {
    return <AlertConversation record={alert.record} name={name} />;
  }
  if (alert.record.search) {
    return <AlertSearches record={alert.record} device={device} />;
  }
  if (alert.record.file_changed) {
    return <Typography variant="body2">{t('safety.alerts.video.file_changed')}</Typography>;
  }
  if (alert.record.frame_only) {
    return (
      <Stack spacing={1}>
        <Typography variant="body2">{t('safety.alerts.video.frame_only')}</Typography>
        <AlertPhoto
          deviceId={deviceId}
          alertId={alert.id}
          photo={alert.photo}
          deletion={deletion}
        />
      </Stack>
    );
  }
  if (alert.record.video) {
    return (
      <AlertVideo
        deviceId={deviceId}
        alertId={alert.id}
        video={alert.photo}
        flaggedAtMs={alert.record.flagged_at_ms ?? []}
        deletion={deletion}
      />
    );
  }
  return (
    <AlertPhoto deviceId={deviceId} alertId={alert.id} photo={alert.photo} deletion={deletion} />
  );
}

/** The text record: when, where and what kind of file, and how to find it on the phone. */
function Facts({ alert }: { alert: SafetyFindingDetail }) {
  const { t } = useTranslation('away');
  const zone = useHouseholdZone();
  const { record } = alert;
  const where = record.name
    ? t(`safety.alerts.${alert.kind === 'sexual_path' ? 'find_sexual' : 'find'}`, {
        name: record.name,
        folder: record.folder ?? '',
      })
    : null;
  const flaggedFor = record.categories?.map((category) =>
    t(`safety.alerts.category.${category}`, { defaultValue: category }),
  );
  const rows: [string, string | undefined][] = [
    [t('safety.alerts.fact.categories'), flaggedFor?.join(', ')],
    [t('safety.alerts.fact.found'), formatTimestamp(alert.found_at, zone)],
    [t('safety.alerts.fact.with'), record.party],
    [
      t('safety.alerts.fact.message_source'),
      record.message && record.source
        ? t(`safety.alerts.message_source.${record.source}`, { defaultValue: record.source })
        : undefined,
    ],
    [
      t('safety.alerts.fact.browser'),
      record.search && record.browser
        ? t(`safety.alerts.browser.${record.browser}`, { defaultValue: record.browser })
        : undefined,
    ],
    [
      t('safety.alerts.fact.engine'),
      record.search && record.engine
        ? t(`safety.alerts.engine.${record.engine}`, { defaultValue: record.engine })
        : undefined,
    ],
    [
      t('safety.alerts.fact.found_by'),
      record.setup
        ? t(record.message ? 'safety.alerts.setup_messages' : 'safety.alerts.setup')
        : undefined,
    ],
    [
      t('safety.alerts.fact.dated'),
      record.dated_ms === undefined
        ? undefined
        : formatTimestamp(new Date(record.dated_ms).toISOString(), zone),
    ],
    [t('safety.alerts.fact.name'), record.name],
    [t('safety.alerts.fact.folder'), record.folder],
    [t('safety.alerts.fact.type'), record.mime_type],
    [
      t('safety.alerts.fact.size'),
      record.size_bytes === undefined
        ? undefined
        : `${String(Math.round(record.size_bytes / BYTES_PER_KILOBYTE))} KB`,
    ],
    [
      t('safety.alerts.fact.dimensions'),
      record.width && record.height
        ? `${String(record.width)} × ${String(record.height)}`
        : undefined,
    ],
    [
      t('safety.alerts.fact.length'),
      record.duration_ms === undefined ? undefined : formatPlayTime(record.duration_ms),
    ],
    [
      t('safety.alerts.fact.frames'),
      record.frames_checked === undefined ? undefined : String(record.frames_checked),
    ],
    [
      t('safety.alerts.fact.heard'),
      alert.heard?.length
        ? alert.heard
            .map((category) => t(`safety.alerts.category.${category}`, { defaultValue: category }))
            .join(', ')
        : undefined,
    ],
    [
      t('safety.alerts.fact.flagged_at'),
      record.flagged_at_ms?.length
        ? record.flagged_at_ms.map(formatPlayTime).join(', ')
        : undefined,
    ],
  ];
  return (
    <Stack spacing={1}>
      {where && <Typography variant="body2">{where}</Typography>}
      <Box
        component="dl"
        sx={{ m: 0, display: 'grid', gridTemplateColumns: 'auto 1fr', columnGap: 2, rowGap: 0.5 }}
      >
        {rows
          .filter(([, value]) => value)
          .map(([label, value]) => (
            <Box key={label} sx={{ display: 'contents' }}>
              <Typography component="dt" variant="body2" color="text.secondary">
                {label}
              </Typography>
              <Typography component="dd" variant="body2" sx={{ m: 0 }}>
                {value}
              </Typography>
            </Box>
          ))}
      </Box>
    </Stack>
  );
}
