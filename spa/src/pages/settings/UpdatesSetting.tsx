import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogContentText from '@mui/material/DialogContentText';
import DialogTitle from '@mui/material/DialogTitle';
import FormControlLabel from '@mui/material/FormControlLabel';
import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import Switch from '@mui/material/Switch';
import Typography from '@mui/material/Typography';
import { useId, useState } from 'react';
import { useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import {
  type UpdatesView,
  type UpgradeJob,
  updateKeys,
  updatesApi,
  useUpdatesQuery,
} from '@/api/endpoints/updates';
import { useRemote } from '@/auth/useRemote';
import { AtHomeOnlyNote } from '@/components/AtHomeOnly';
import { StatusChip, type StatusTone } from '@/components/badges';
import { BusyButton } from '@/components/BusyButton';
import { RhfTextField } from '@/components/form/RhfTextField';
import { MoreDetails } from '@/components/MoreDetails';
import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

const INVALIDATE = [updateKeys.all];
const FINAL_TONE: Partial<Record<UpgradeJob['phase'], StatusTone>> = {
  done: 'allowed',
  failed: 'blocked',
  refused: 'pending',
};

type Asking = 'upgrade' | 'go_back';

interface PasswordForm {
  admin_password: string;
}

/** The version this box runs, a newer release when there
 *  is one, Upgrade now and Go back (internal #749). The host's upgrade service does
 *  the work; this only asks it and shows how far it got. */
export function UpdatesSetting() {
  const { t } = useTranslation('settings');
  const query = useUpdatesQuery();
  return (
    <>
      <Hint>{t('updates.summary')}</Hint>
      <AtHomeOnlyNote />
      <MoreDetails>
        <Hint>{t('updates.hint')}</Hint>
      </MoreDetails>
      <QueryState query={query}>{(data) => <UpdatesBody data={data} />}</QueryState>
    </>
  );
}

function UpdatesBody({ data }: { data: UpdatesView }) {
  const { t } = useTranslation('settings');
  const [asking, setAsking] = useState<Asking | null>(null);
  if (!data.service_installed) {
    return <Alert severity="info">{t('updates.not_installed')}</Alert>;
  }
  const development = data.installed?.version == null;
  return (
    <Stack spacing={2}>
      <Typography>
        {development
          ? t('updates.running_development')
          : t('updates.running', { version: data.installed?.version })}
      </Typography>
      <JobLine data={data} />
      {!development && <LatestRelease data={data} onAsk={setAsking} />}
      {!development && data.go_back && !data.busy && <GoBackLine data={data} onAsk={setAsking} />}
      {!development && <CheckSwitch data={data} />}
      {asking && (
        <PasswordDialog
          asking={asking}
          version={
            asking === 'upgrade' ? (data.latest?.version ?? '') : (data.go_back?.to_version ?? '')
          }
          onClose={() => {
            setAsking(null);
          }}
        />
      )}
    </Stack>
  );
}

/** Looks for a newer release at once; nothing on a box that can't. */
export function CheckForUpdates({ data }: { data: UpdatesView | undefined }) {
  const { t } = useTranslation('settings');
  const check = useActionMutation({ mutationFn: updatesApi.check, invalidate: INVALIDATE });
  if (!data?.service_installed || data.installed?.version == null) return null;
  return (
    <BusyButton
      size="small"
      variant="outlined"
      busy={check.isPending}
      busyLabel={t('updates.checking')}
      disabled={data.busy}
      onClick={() => {
        check.mutate();
      }}
    >
      {t('updates.check_now')}
    </BusyButton>
  );
}

/** The newest release, its notes, and Upgrade now. */
function LatestRelease({ data, onAsk }: { data: UpdatesView; onAsk: (asking: Asking) => void }) {
  const { t } = useTranslation('settings');
  const remote = useRemote();
  const latest = data.latest;
  return (
    <Stack spacing={1}>
      {data.update_available && latest ? (
        <Alert severity="info">
          <Stack spacing={1}>
            <span>{t('updates.available', { version: latest.version })}</span>
            {latest.has_apk && <span>{t('updates.apk_reminder')}</span>}
            {latest.notes && (
              <MoreDetails>
                <Typography component="pre" variant="body2" sx={{ whiteSpace: 'pre-wrap', m: 0 }}>
                  {latest.notes}
                </Typography>
              </MoreDetails>
            )}
            {latest.url && (
              <Link href={latest.url} target="_blank" rel="noopener noreferrer">
                {t('updates.release_page')}
              </Link>
            )}
          </Stack>
        </Alert>
      ) : (
        data.enabled &&
        data.checked_at &&
        !data.check_error && <Hint>{t('updates.up_to_date')}</Hint>
      )}
      {data.check_error && (
        <Alert severity="warning">{t('updates.check_error', { error: data.check_error })}</Alert>
      )}
      {data.checked_at && (
        <Hint>
          {t('updates.checked_at')} <Timestamp value={data.checked_at} />
        </Hint>
      )}
      {data.update_available && (
        <Box>
          <Button
            variant="contained"
            disabled={data.busy || !data.can_ask || remote}
            onClick={() => {
              onAsk('upgrade');
            }}
          >
            {t('updates.upgrade_now')}
          </Button>
        </Box>
      )}
      {!data.can_ask && <Hint>{t('updates.cant_ask')}</Hint>}
    </Stack>
  );
}

function GoBackLine({ data, onAsk }: { data: UpdatesView; onAsk: (asking: Asking) => void }) {
  const { t } = useTranslation('settings');
  const remote = useRemote();
  if (!data.go_back) return null;
  return (
    <Stack spacing={1}>
      <Hint>
        {t('updates.go_back_hint', { version: data.go_back.to_version })}{' '}
        {t('updates.go_back_taken')} <Timestamp value={data.go_back.taken_at} />
      </Hint>
      <Box>
        <Button
          color="warning"
          disabled={!data.can_ask || remote}
          onClick={() => {
            onAsk('go_back');
          }}
        >
          {t('updates.go_back', { version: data.go_back.to_version })}
        </Button>
      </Box>
    </Stack>
  );
}

/** The last upgrade or go-back the host ran: its step while it runs, and how
 *  it ended. */
function JobLine({ data }: { data: UpdatesView }) {
  const { t } = useTranslation('settings');
  const job = data.job;
  if (!job) return null;
  const tone = FINAL_TONE[job.phase];
  const version = job.to_version ?? '';
  return (
    <Stack spacing={1}>
      <Stack direction="row" spacing={1} sx={{ alignItems: 'center', flexWrap: 'wrap' }}>
        <StatusChip tone={tone ?? 'neutral'} label={t(`updates.phases.${job.phase}`)} />
        <Typography variant="body2">
          {t(job.action === 'go_back' ? 'updates.job_go_back' : 'updates.job_upgrade', {
            version,
          })}
        </Typography>
      </Stack>
      {data.busy && <Hint>{t('updates.busy_hint')}</Hint>}
      {job.detail && <Typography variant="body2">{job.detail}</Typography>}
      {job.log_tail.length > 0 && (
        <MoreDetails>
          <Typography
            component="pre"
            variant="body2"
            sx={{ whiteSpace: 'pre-wrap', fontFamily: 'monospace', m: 0 }}
          >
            {job.log_tail.join('\n')}
          </Typography>
        </MoreDetails>
      )}
    </Stack>
  );
}

function CheckSwitch({ data }: { data: UpdatesView }) {
  const { t } = useTranslation('settings');
  const save = useActionMutation({ mutationFn: updatesApi.setEnabled, invalidate: INVALIDATE });
  return (
    <FormControlLabel
      control={
        <Switch
          checked={data.enabled}
          disabled={save.isPending}
          onChange={(e) => {
            save.mutate(e.target.checked);
          }}
        />
      }
      label={t('updates.check_switch')}
    />
  );
}

/** Upgrade now and Go back each need the admin password again. */
function PasswordDialog({
  asking,
  version,
  onClose,
}: {
  asking: Asking;
  version: string;
  onClose: () => void;
}) {
  const { t } = useTranslation(['settings', 'common']);
  const titleId = useId();
  const form = useForm<PasswordForm>({ defaultValues: { admin_password: '' } });
  const fieldErrors = useServerFieldErrors(form.setError, ['admin_password']);
  const close = () => {
    form.reset();
    onClose();
  };
  const ask = useActionMutation({
    mutationFn: asking === 'upgrade' ? updatesApi.upgrade : updatesApi.goBack,
    invalidate: INVALIDATE,
    onSuccess: close,
    onError: fieldErrors,
  });
  const key = asking === 'upgrade' ? 'updates.upgrade_dialog' : 'updates.go_back_dialog';
  return (
    <Dialog open onClose={close} aria-labelledby={titleId} fullWidth maxWidth="sm">
      <form
        noValidate
        onSubmit={(e) =>
          void form.handleSubmit((values) => {
            ask.mutate(values);
          })(e)
        }
      >
        <DialogTitle id={titleId}>{t(`${key}.title`, { version })}</DialogTitle>
        <DialogContent>
          <Stack spacing={2}>
            <DialogContentText>{t(`${key}.body`, { version })}</DialogContentText>
            <RhfTextField
              control={form.control}
              name="admin_password"
              type="password"
              label={t('updates.password')}
              autoComplete="current-password"
              rules={{ required: t('updates.password_required') }}
            />
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={close}>{t('common:actions.cancel')}</Button>
          <BusyButton
            type="submit"
            variant="contained"
            color={asking === 'upgrade' ? 'primary' : 'warning'}
            busy={ask.isPending}
            busyLabel={t('updates.asking')}
          >
            {t(`${key}.confirm`, { version })}
          </BusyButton>
        </DialogActions>
      </form>
    </Dialog>
  );
}
