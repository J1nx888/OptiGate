import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { awayApi, type SafetyPhoto } from '@/api/endpoints/awayFromHome';
import { formatPlayTime, formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

import { AlertTranscript } from './AlertTranscript';
import type { PhotoDeletion } from './usePhotoDeletion';

const MS_PER_SECOND = 1000;
// Only the length and the first frame until it plays.
const PRELOAD = 'metadata';

/** The video of an alert flagged for weapons, drugs or its words (internal #534
 *  step 4, design note 7.4). Nothing is asked for until a parent chooses to
 *  watch; the player then asks the box for a range at a time, and the box
 *  writes the look to Events. The flagged moments are buttons that jump, and
 *  so is each line of its transcript (step 4d). */
export function AlertVideo({
  deviceId,
  alertId,
  video,
  flaggedAtMs,
  deletion,
}: {
  deviceId: number;
  alertId: number;
  video: SafetyPhoto | null;
  flaggedAtMs: number[];
  deletion: PhotoDeletion;
}) {
  const { t } = useTranslation('away');
  const zone = useHouseholdZone();
  const [watching, setWatching] = useState(false);
  const [failed, setFailed] = useState(false);
  const player = useRef<HTMLVideoElement>(null);
  const startAt = useRef<number | null>(null);

  if (video?.state !== 'stored') {
    return (
      <Typography variant="body2">
        {t(`safety.alerts.video.${video === null ? 'text_only' : video.state}`)}
      </Typography>
    );
  }

  /** Before the player is there, it starts at that moment once it knows the video's length. */
  const jump = (ms: number) => {
    const element = player.current;
    if (element) {
      element.currentTime = ms / MS_PER_SECOND;
      return;
    }
    startAt.current = ms;
    setWatching(true);
  };

  return (
    <Stack spacing={1.5}>
      <Typography variant="body2">{t('safety.alerts.other.text')}</Typography>
      <Typography variant="body2" color="text.secondary">
        {t('safety.alerts.video.stored', { until: formatTimestamp(video.kept_until, zone) })}
      </Typography>
      {watching && (
        <Box
          component="video"
          ref={player}
          controls
          autoPlay
          preload={PRELOAD}
          src={awayApi.safetyVideoUrl(deviceId, alertId)}
          aria-label={t('safety.alerts.video.alt')}
          onLoadedMetadata={(event) => {
            if (startAt.current !== null)
              event.currentTarget.currentTime = startAt.current / MS_PER_SECOND;
            startAt.current = null;
          }}
          onError={() => {
            setFailed(true);
          }}
          sx={{ maxWidth: '100%', maxHeight: '60vh', alignSelf: 'center', bgcolor: 'common.black' }}
        />
      )}
      {failed && <Alert severity="error">{t('safety.alerts.video.unplayable')}</Alert>}
      {flaggedAtMs.length > 0 && (
        <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap', alignItems: 'center' }}>
          <Typography variant="body2" color="text.secondary">
            {t('safety.alerts.video.flagged_at')}
          </Typography>
          {flaggedAtMs.map((ms) => (
            <Button
              key={ms}
              size="small"
              variant="text"
              onClick={() => {
                jump(ms);
              }}
            >
              {formatPlayTime(ms)}
            </Button>
          ))}
        </Stack>
      )}
      {video.transcript && (
        <AlertTranscript
          deviceId={deviceId}
          alertId={alertId}
          state={video.transcript}
          onJump={jump}
        />
      )}
      {deletion.failed && <Alert severity="error">{t('safety.alerts.video.delete_failed')}</Alert>}
      <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap' }}>
        {!watching && (
          <Button
            variant="outlined"
            onClick={() => {
              setWatching(true);
            }}
          >
            {t('safety.alerts.video.show')}
          </Button>
        )}
        <Button
          color="error"
          disabled={deletion.pending}
          onClick={() => {
            void deletion.ask();
          }}
        >
          {t('safety.alerts.other.delete')}
        </Button>
      </Stack>
    </Stack>
  );
}
