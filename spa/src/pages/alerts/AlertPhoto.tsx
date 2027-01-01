import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import CircularProgress from '@mui/material/CircularProgress';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useMutation } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { awayApi, type SafetyPhoto } from '@/api/endpoints/awayFromHome';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';

import { PhotoOrientation } from './PhotoOrientation';
import type { PhotoDeletion } from './usePhotoDeletion';

/** The photo of an alert flagged for weapons, drugs or its words (internal #534,
 *  design note 7.4). It's fetched only when a parent asks, each look is an
 *  Events entry, and it lives only in the canvas while the alert is open. */
export function AlertPhoto({
  deviceId,
  alertId,
  photo,
  deletion,
}: {
  deviceId: number;
  alertId: number;
  photo: SafetyPhoto | null;
  deletion: PhotoDeletion;
}) {
  const { t } = useTranslation('away');

  if (photo?.state !== 'stored') {
    return (
      <Typography variant="body2">
        {t(`safety.alerts.other.${photo === null ? 'text_only' : photo.state}`)}
      </Typography>
    );
  }

  return <StoredPhoto deviceId={deviceId} alertId={alertId} photo={photo} deletion={deletion} />;
}

/** Lets the picture go when the alert closes or the photo is deleted. */
function StoredPhoto({
  deviceId,
  alertId,
  photo,
  deletion,
}: {
  deviceId: number;
  alertId: number;
  photo: SafetyPhoto;
  deletion: PhotoDeletion;
}) {
  const { t } = useTranslation('away');
  const zone = useHouseholdZone();
  const [picture, setPicture] = useState<ImageBitmap | null>(null);
  const shown = useRef(true);

  useEffect(() => {
    shown.current = true;
    return () => {
      shown.current = false;
    };
  }, []);
  useEffect(() => () => picture?.close(), [picture]);

  const show = useMutation({
    mutationFn: async () => {
      const opened = await createImageBitmap(await awayApi.viewSafetyPhoto({ deviceId, alertId }));
      if (shown.current) setPicture(opened);
      else opened.close();
    },
  });

  return (
    <Stack spacing={1.5}>
      <Typography variant="body2">{t('safety.alerts.other.text')}</Typography>
      <Typography variant="body2" color="text.secondary">
        {t('safety.alerts.other.stored', {
          until: formatTimestamp(photo.kept_until, zone),
        })}
      </Typography>
      {picture && <Picture picture={picture} rotation={photo.rotation} />}
      {show.isError && <Alert severity="error">{t('safety.alerts.other.unreadable')}</Alert>}
      {deletion.failed && <Alert severity="error">{t('safety.alerts.other.delete_failed')}</Alert>}
      <Stack direction="row" spacing={1} sx={{ flexWrap: 'wrap' }}>
        {!picture && (
          <Button
            variant="outlined"
            disabled={show.isPending}
            startIcon={
              show.isPending ? (
                <CircularProgress size={16} aria-label={t('safety.alerts.other.loading')} />
              ) : undefined
            }
            onClick={() => {
              show.mutate();
            }}
          >
            {t('safety.alerts.other.show')}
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

/** Drawn on a canvas: the page's security policy allows no picture from anywhere else. */
function Picture({ picture, rotation }: { picture: ImageBitmap; rotation: number }) {
  const { t } = useTranslation('away');
  const canvas = useRef<HTMLCanvasElement>(null);
  const orientation = new PhotoOrientation(rotation);
  const size = orientation.size(picture.width, picture.height);

  useEffect(() => {
    const context = canvas.current?.getContext('2d');
    if (!context) return;
    context.setTransform(
      ...new PhotoOrientation(rotation).transform(picture.width, picture.height),
    );
    context.drawImage(picture, 0, 0);
  }, [picture, rotation]);

  return (
    <Box
      component="canvas"
      ref={canvas}
      role="img"
      aria-label={t('safety.alerts.other.alt')}
      width={size.width}
      height={size.height}
      sx={{ maxWidth: '100%', maxHeight: '60vh', objectFit: 'contain', alignSelf: 'center' }}
    />
  );
}
