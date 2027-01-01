import { faBell, faBellSlash } from '@fortawesome/free-solid-svg-icons';
import { FontAwesomeIcon } from '@fortawesome/react-fontawesome';
import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { type AlertsOffer, kidsActions, kidsKeys } from './api';
import { DevicePush } from './devicePush';

type AlertsState = 'on' | 'off' | 'blocked';

/** The bell at the top of every section (mockup B). Shows nothing when
 *  alerts aren't offered to this device or the browser can't do them. */
export function AlertsBar({ offer, device }: { offer: AlertsOffer; device?: DevicePush }) {
  const { t } = useTranslation('kids');
  const queryClient = useQueryClient();
  const [push] = useState(() => device ?? new DevicePush());
  const [held, setHeld] = useState<boolean | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!offer.offered) {
      void push.forget().catch(() => undefined);
      return;
    }

    if (!push.supported) return;

    let live = true;

    void push
      .current()
      .then((subscription) => {
        if (live) setHeld(subscription !== null);
      })
      .catch(() => {
        if (live) setHeld(false);
      });

    return () => {
      live = false;
    };
  }, [offer.offered, offer.subscribed, push]);

  if (!offer.offered || !push.supported || held === null) return null;

  const state: AlertsState = push.blocked ? 'blocked' : offer.subscribed && held ? 'on' : 'off';

  async function change(action: () => Promise<void>) {
    setBusy(true);
    setFailed(false);

    try {
      await action();
      await queryClient.invalidateQueries({ queryKey: kidsKeys.home });
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  const turnOn = () =>
    change(async () => {
      const subscription = await push.turnOn(offer.public_key ?? '');

      if (!subscription) return;

      await kidsActions.alertsOn(subscription);
      setHeld(true);
    });

  const turnOff = () =>
    change(async () => {
      const endpoint = await push.turnOff();

      if (endpoint) await kidsActions.alertsOff(endpoint);
      setHeld(false);
    });

  return (
    <>
      <Stack direction="row" sx={{ alignItems: 'center', justifyContent: 'space-between', mb: 2 }}>
        <Typography color="text.secondary">{t('alerts.brand')}</Typography>
        <Button
          size="small"
          onClick={() => {
            setOpen(true);
          }}
          startIcon={<FontAwesomeIcon icon={state === 'on' ? faBell : faBellSlash} aria-hidden />}
        >
          {state === 'on' ? t('alerts.bell_on') : t('alerts.bell_off')}
        </Button>
      </Stack>
      <Dialog
        open={open}
        onClose={() => {
          setOpen(false);
        }}
        aria-labelledby="kids-alerts-title"
        fullWidth
        maxWidth="xs"
      >
        <DialogTitle id="kids-alerts-title">{t('alerts.title')}</DialogTitle>
        <DialogContent>
          {state === 'blocked' && <Alert severity="info">{t('alerts.blocked')}</Alert>}
          {state === 'on' && <Typography>{t('alerts.on')}</Typography>}
          {state === 'off' && <Typography>{t('alerts.offer')}</Typography>}
          {failed && (
            <Alert severity="error" sx={{ mt: 2 }}>
              {t('alerts.failed')}
            </Alert>
          )}
        </DialogContent>
        <DialogActions>
          <Button
            onClick={() => {
              setOpen(false);
            }}
          >
            {t('alerts.close')}
          </Button>
          {state === 'off' && (
            <Button variant="contained" disabled={busy} onClick={() => void turnOn()}>
              {t('alerts.turn_on')}
            </Button>
          )}
          {state === 'on' && (
            <Button disabled={busy} onClick={() => void turnOff()}>
              {t('alerts.turn_off')}
            </Button>
          )}
        </DialogActions>
      </Dialog>
    </>
  );
}
