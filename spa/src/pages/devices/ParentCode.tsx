import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogContentText from '@mui/material/DialogContentText';
import DialogTitle from '@mui/material/DialogTitle';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useId, useState } from 'react';
import { useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import { awayApi, type ParentCodeResponse } from '@/api/endpoints/awayFromHome';
import { BusyButton } from '@/components/BusyButton';
import { RhfTextField } from '@/components/form/RhfTextField';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

const QR_SIZE = 200;

interface PasswordForm {
  admin_password: string;
}

/** The phone's parent code (internal #484): after the admin password again, the
 *  current code and, on request, the QR code for an authenticator app.
 *  Nothing stays in the page once the dialog closes. */
export function ParentCodeSection({
  deviceId,
  name,
  available,
  remote,
}: {
  deviceId: number;
  name: string;
  available: boolean;
  remote: boolean;
}) {
  const { t } = useTranslation('away');
  const [open, setOpen] = useState(false);
  return (
    <Stack spacing={1}>
      <Typography variant="subtitle2" component="h3">
        {t('parent_code.title')}
      </Typography>
      <Hint>{t(available ? 'parent_code.hint' : 'parent_code.none')}</Hint>
      {available && (
        <Box>
          <Button
            disabled={remote}
            onClick={() => {
              setOpen(true);
            }}
          >
            {t('parent_code.show')}
          </Button>
        </Box>
      )}
      {open && (
        <ParentCodeDialog
          deviceId={deviceId}
          name={name}
          onClose={() => {
            setOpen(false);
          }}
        />
      )}
    </Stack>
  );
}

function ParentCodeDialog({
  deviceId,
  name,
  onClose,
}: {
  deviceId: number;
  name: string;
  onClose: () => void;
}) {
  const { t } = useTranslation(['away', 'common']);
  const titleId = useId();
  const [shown, setShown] = useState<ParentCodeResponse | null>(null);
  const [qrShown, setQrShown] = useState(false);
  const form = useForm<PasswordForm>({ defaultValues: { admin_password: '' } });
  const fieldErrors = useServerFieldErrors(form.setError, ['admin_password']);
  const reveal = useActionMutation({
    mutationFn: awayApi.parentCode,
    onSuccess: (result) => {
      // The password never stays in the page.
      form.reset();
      setShown(result);
    },
    onError: fieldErrors,
  });
  const close = () => {
    form.reset();
    setShown(null);
    onClose();
  };
  return (
    <Dialog open onClose={close} aria-labelledby={titleId} fullWidth maxWidth="xs">
      <form
        noValidate
        onSubmit={(e) =>
          void form.handleSubmit((values) => {
            reveal.mutate({ deviceId, ...values });
          })(e)
        }
      >
        <DialogTitle id={titleId}>{t('parent_code.dialog_title', { name })}</DialogTitle>
        <DialogContent>
          {shown ? (
            <Stack spacing={2}>
              <Typography
                variant="h4"
                component="p"
                aria-label={t('parent_code.code_aria')}
                sx={{ fontFamily: 'monospace', letterSpacing: '0.2em', textAlign: 'center' }}
              >
                {shown.code}
              </Typography>
              <Alert severity="info">
                {t('parent_code.expires', { seconds: shown.seconds_left })}
              </Alert>
              {qrShown ? (
                <Stack spacing={1} sx={{ alignItems: 'center' }}>
                  <img
                    src={shown.authenticator_qr}
                    alt={t('parent_code.qr_alt')}
                    width={QR_SIZE}
                    height={QR_SIZE}
                  />
                  <Alert severity="warning">{t('parent_code.qr_warning')}</Alert>
                </Stack>
              ) : (
                <Box>
                  <Button
                    onClick={() => {
                      setQrShown(true);
                    }}
                  >
                    {t('parent_code.add_authenticator')}
                  </Button>
                </Box>
              )}
            </Stack>
          ) : (
            <Stack spacing={2}>
              <DialogContentText>{t('parent_code.dialog_body')}</DialogContentText>
              <RhfTextField
                control={form.control}
                name="admin_password"
                type="password"
                label={t('parent_code.password')}
                autoComplete="current-password"
                rules={{ required: t('parent_code.password_required') }}
              />
            </Stack>
          )}
        </DialogContent>
        <DialogActions>
          <Button onClick={close}>{t(shown ? 'qr.done' : 'common:actions.cancel')}</Button>
          {!shown && (
            <BusyButton
              type="submit"
              variant="contained"
              busy={reveal.isPending}
              busyLabel={t('parent_code.busy')}
            >
              {t('parent_code.confirm')}
            </BusyButton>
          )}
        </DialogActions>
      </form>
    </Dialog>
  );
}
