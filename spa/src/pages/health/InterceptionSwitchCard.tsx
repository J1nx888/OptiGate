import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogContentText from '@mui/material/DialogContentText';
import DialogTitle from '@mui/material/DialogTitle';
import FormControl from '@mui/material/FormControl';
import FormControlLabel from '@mui/material/FormControlLabel';
import FormLabel from '@mui/material/FormLabel';
import Radio from '@mui/material/Radio';
import RadioGroup from '@mui/material/RadioGroup';
import Stack from '@mui/material/Stack';
import { useId, useState } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import {
  healthKeys,
  type InterceptionOff,
  type InterceptionOffDuration,
  turnInterceptionOff,
  turnInterceptionOn,
} from '@/api/endpoints/health';
import { BusyButton } from '@/components/BusyButton';
import { RhfTextField } from '@/components/form/RhfTextField';
import { MoreDetails } from '@/components/MoreDetails';
import { Hint, SectionCard } from '@/components/SectionCard';
import { formatTimestamp } from '@/datetime/format';
import { useHouseholdZone } from '@/datetime/useHouseholdZone';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useScrollToHash } from '@/hooks/useScrollToHash';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';
import { WHOLE_HOUSE } from '@/pages/system/sections';

import { RICH } from './richText';

const DURATIONS: InterceptionOffDuration[] = ['15m', '1h', 'until_on'];

interface OffForm {
  duration: InterceptionOffDuration;
  admin_password: string;
}

/** Who turned interception off, when, and until when. */
function OffText({ off }: { off: InterceptionOff }) {
  const { t } = useTranslation('health');
  const zone = useHouseholdZone();
  if (off.unreadable) {
    return <Trans t={t} i18nKey="switch.off_unreadable" components={RICH} />;
  }
  return (
    <Trans
      t={t}
      i18nKey={off.until ? 'switch.off_until' : 'switch.off_until_on'}
      values={{
        by: off.by ?? t('switch.someone'),
        at: formatTimestamp(off.at, zone),
        until: formatTimestamp(off.until, zone),
      }}
      components={RICH}
    />
  );
}

/** Asks how long for and the admin password again: a signed-in session
 *  alone must not be enough to turn filtering off (internal #142). */
function TurnOffDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { t } = useTranslation(['health', 'common']);
  const titleId = useId();
  const durationId = useId();
  const form = useForm<OffForm>({ defaultValues: { duration: '15m', admin_password: '' } });
  const fieldErrors = useServerFieldErrors(form.setError, ['duration', 'admin_password']);
  const close = () => {
    // The password never stays in the page.
    form.reset();
    onClose();
  };
  const turnOff = useActionMutation({
    mutationFn: turnInterceptionOff,
    invalidate: [healthKeys.view],
    onSuccess: close,
    onError: fieldErrors,
  });
  return (
    <Dialog open={open} onClose={close} aria-labelledby={titleId} fullWidth maxWidth="xs">
      <form
        noValidate
        onSubmit={(e) =>
          void form.handleSubmit((values) => {
            turnOff.mutate(values);
          })(e)
        }
      >
        <DialogTitle id={titleId}>{t('switch.dialog.title')}</DialogTitle>
        <DialogContent>
          <Stack spacing={2}>
            <DialogContentText>{t('switch.dialog.body')}</DialogContentText>
            <FormControl>
              <FormLabel id={durationId}>{t('switch.dialog.duration')}</FormLabel>
              <Controller
                name="duration"
                control={form.control}
                render={({ field }) => (
                  <RadioGroup aria-labelledby={durationId} {...field}>
                    {DURATIONS.map((duration) => (
                      <FormControlLabel
                        key={duration}
                        value={duration}
                        control={<Radio />}
                        label={t(`switch.dialog.durations.${duration}`)}
                      />
                    ))}
                  </RadioGroup>
                )}
              />
            </FormControl>
            <RhfTextField
              control={form.control}
              name="admin_password"
              type="password"
              label={t('switch.dialog.password')}
              autoComplete="current-password"
              helperText={t('switch.dialog.password_hint')}
              rules={{ required: t('switch.dialog.password_required') }}
            />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={close}>{t('common:actions.cancel')}</Button>
          <BusyButton
            type="submit"
            variant="contained"
            color="error"
            busy={turnOff.isPending}
            busyLabel={t('switch.dialog.busy')}
          >
            {t('switch.dialog.confirm')}
          </BusyButton>
        </DialogActions>
      </form>
    </Dialog>
  );
}

/** Turns interception off and back on from the dashboard (internal #142),
 *  instead of `docker compose stop` over SSH. */
export function InterceptionSwitchCard({ off }: { off: InterceptionOff | null }) {
  const { t } = useTranslation('health');
  const confirm = useConfirm();
  const [dialogOpen, setDialogOpen] = useState(false);
  // The banner on every page links here.
  useScrollToHash(true);
  const turnOn = useActionMutation({
    mutationFn: turnInterceptionOn,
    invalidate: [healthKeys.view],
  });
  const onTurnOn = async () => {
    const ok = await confirm({
      title: t('switch.confirm_on_title'),
      body: t('switch.confirm_on_body'),
      confirmLabel: t('switch.turn_on'),
      destructive: false,
    });
    if (ok) turnOn.mutate(undefined);
  };
  return (
    <SectionCard title={t('switch.title')} id={WHOLE_HOUSE} highlight={off !== null} atHomeOnly>
      {off ? (
        <Stack spacing={1.5}>
          <Alert severity="warning">
            <OffText off={off} />
          </Alert>
          <div>
            <BusyButton
              variant="contained"
              busy={turnOn.isPending}
              busyLabel={t('switch.turning_on')}
              onClick={() => void onTurnOn()}
            >
              {t('switch.turn_on')}
            </BusyButton>
          </div>
        </Stack>
      ) : (
        <Stack spacing={1.5}>
          <Hint>{t('switch.on')}</Hint>
          <MoreDetails>
            <Hint>{t('switch.about')}</Hint>
          </MoreDetails>
          <div>
            <Button
              variant="outlined"
              color="error"
              onClick={() => {
                setDialogOpen(true);
              }}
            >
              {t('switch.turn_off')}
            </Button>
          </div>
        </Stack>
      )}
      <TurnOffDialog
        open={dialogOpen}
        onClose={() => {
          setDialogOpen(false);
        }}
      />
    </SectionCard>
  );
}
