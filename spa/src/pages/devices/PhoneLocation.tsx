import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import CircularProgress from '@mui/material/CircularProgress';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  AWAY_INVALIDATE,
  awayApi,
  type LocationPosition,
  type LocationState,
  type ManagedLocation,
} from '@/api/endpoints/awayFromHome';
import { deviceKeys } from '@/api/endpoints/devices';
import type { ApiError } from '@/api/errors';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { pushNotice } from '@/stores/noticeStore';

/** A position older than this is called out: the phone may have moved. */
const STALE_MS = 15 * 60 * 1000;

/** How often the page asks whether the phone answered a Locate now. */
const LOCATE_POLL_MS = 3_000;

/** After this the page shows the last position the phone sent. */
const LOCATE_TIMEOUT_MS = 90_000;

/** Where a managed phone is (internal #532). Sharing is turned on per phone, at
 *  home only; looking and Locate now work from away, and Events records every look.
 *  The page loads the position only when asked: after Locate now, once
 *  the phone answered. */
export function PhoneLocationSection({
  deviceId,
  name,
  location,
  state,
  remote,
}: {
  deviceId: number;
  name: string;
  location: ManagedLocation;
  state: LocationState | null;
  remote: boolean;
}) {
  const { t } = useTranslation('away');
  const confirm = useConfirm();
  const [position, setPosition] = useState<LocationPosition | null | undefined>(undefined);
  const setLocation = useActionMutation({
    mutationFn: awayApi.setLocation,
    invalidate: AWAY_INVALIDATE,
    onSuccess: () => {
      setPosition(undefined);
    },
  });
  const look = useMutation<Awaited<ReturnType<typeof awayApi.viewLocation>>, ApiError, number>({
    mutationFn: awayApi.viewLocation,
    onSuccess: (result) => {
      setPosition(result.position);
    },
    onError: (error) => {
      pushNotice({ code: error.code, text: error.message, params: error.params, level: 'error' });
    },
  });
  const busy = setLocation.isPending || remote;
  const locating = useLocateNow(deviceId, location.locating === true, () => {
    look.mutate(deviceId);
  });

  const turnOn = async () => {
    const ok = await confirm({
      title: t('location.on_confirm.title', { name }),
      body: t('location.on_confirm.body'),
      confirmLabel: t('location.turn_on'),
    });
    if (ok) setLocation.mutate({ deviceId, sharing: true, unlocked: false });
  };
  const turnOff = async () => {
    const ok = await confirm({
      title: t('location.off_confirm.title', { name }),
      body: t('location.off_confirm.body'),
      confirmLabel: t('location.turn_off'),
    });
    if (ok) setLocation.mutate({ deviceId, sharing: false, unlocked: false });
  };

  return (
    <Stack spacing={1}>
      <Typography variant="subtitle1" component="h3">
        {t('location.title')}
      </Typography>
      {location.sharing ? (
        <>
          <Hint>{t(location.unlocked ? 'location.on_unlocked' : 'location.on_locked')}</Hint>
          {state && state !== 'sharing' && (
            <Alert severity={state === 'waiting' ? 'info' : 'warning'}>
              {t(`location.state.${state}`)}
            </Alert>
          )}
          {locating.waiting && (
            <Alert severity="info" icon={<CircularProgress size={20} aria-hidden />}>
              {t('location.locating')}
            </Alert>
          )}
          {locating.late && !locating.waiting && (
            <Alert severity="warning">{t('location.locate_late')}</Alert>
          )}
          {position !== undefined && <PositionView position={position} />}
          <Stack direction="row" useFlexGap sx={{ flexWrap: 'wrap', gap: 1 }}>
            <Button
              variant="contained"
              disabled={locating.waiting || locating.starting}
              onClick={locating.start}
            >
              {t('location.locate')}
            </Button>
            <Button
              disabled={look.isPending || locating.waiting}
              onClick={() => {
                look.mutate(deviceId);
              }}
            >
              {t(position === undefined ? 'location.show' : 'location.refresh')}
            </Button>
            {position !== undefined && (
              <Button
                onClick={() => {
                  setPosition(undefined);
                }}
              >
                {t('location.hide')}
              </Button>
            )}
            <Button
              disabled={busy}
              onClick={() => {
                setLocation.mutate({ deviceId, sharing: true, unlocked: !location.unlocked });
              }}
            >
              {t(location.unlocked ? 'location.lock' : 'location.unlock')}
            </Button>
            <Button color="error" disabled={busy} onClick={() => void turnOff()}>
              {t('location.turn_off')}
            </Button>
          </Stack>
        </>
      ) : (
        <>
          <Hint>{t('location.off')}</Hint>
          <Box>
            <Button variant="outlined" disabled={busy} onClick={() => void turnOn()}>
              {t('location.turn_on')}
            </Button>
          </Box>
        </>
      )}
    </Stack>
  );
}

/** Locate now: asks the box, then refreshes the device page until the box
 *  says the phone answered (or LOCATE_TIMEOUT_MS passed) and calls
 *  `answered` once. The phone checks in with a fresh position within
 *  seconds over its held connection, or at its next check-in. */
function useLocateNow(deviceId: number, boxLocating: boolean, answered: () => void) {
  const queryClient = useQueryClient();
  const [since, setSince] = useState<number | null>(null);
  const [late, setLate] = useState(false);
  const heard = useRef(false);
  const onAnswer = useRef(answered);
  onAnswer.current = answered;

  const request = useActionMutation({
    mutationFn: awayApi.locate,
    invalidate: AWAY_INVALIDATE,
    onSuccess: () => {
      heard.current = false;
      setLate(false);
      setSince(Date.now());
    },
  });

  useEffect(() => {
    if (since === null) return undefined;

    if (boxLocating) {
      heard.current = true;
    } else if (heard.current) {
      setSince(null);
      onAnswer.current();
      return undefined;
    }

    const timer = window.setInterval(() => {
      if (Date.now() - since > LOCATE_TIMEOUT_MS) {
        setSince(null);
        setLate(true);
        onAnswer.current();
        return;
      }
      void queryClient.invalidateQueries({ queryKey: deviceKeys.all });
    }, LOCATE_POLL_MS);

    return () => {
      window.clearInterval(timer);
    };
  }, [since, boxLocating, queryClient]);

  return {
    waiting: since !== null,
    starting: request.isPending,
    late,
    start: () => {
      request.mutate(deviceId);
    },
  };
}

function PositionView({ position }: { position: LocationPosition | null }) {
  const { t } = useTranslation('away');
  if (position === null) {
    return <Alert severity="info">{t('location.none_yet')}</Alert>;
  }

  const stale = Date.now() - Date.parse(position.fixed_at) > STALE_MS;
  const query = `${String(position.latitude)},${String(position.longitude)}`;
  const mapsUrl = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}`;

  return (
    <Alert severity={stale ? 'warning' : 'success'} icon={false}>
      <Stack spacing={0.5}>
        <Typography variant="body2">
          {t(stale ? 'location.stale' : 'location.fixed')} <Timestamp value={position.fixed_at} />
        </Typography>
        <Typography variant="body2">
          {t('location.coordinates', {
            latitude: position.latitude.toFixed(5),
            longitude: position.longitude.toFixed(5),
            accuracy: position.accuracy_m,
          })}
        </Typography>
        <Link href={mapsUrl} target="_blank" rel="noopener noreferrer">
          {t('location.open_maps')}
        </Link>
      </Stack>
    </Alert>
  );
}
