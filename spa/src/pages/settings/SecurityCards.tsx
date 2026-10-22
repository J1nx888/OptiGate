import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import { type SettingsView, settingsApi } from '@/api/endpoints/settings';
import { useAuthStore } from '@/auth/authStore';
import { BusyButton } from '@/components/BusyButton';
import { FileField } from '@/components/FileField';
import { MoreDetails } from '@/components/MoreDetails';
import { RhfTextField } from '@/components/form/RhfTextField';
import { RememberedAccordion } from '@/components/RememberedAccordion';
import { Hint, SectionCard } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

import { RICH, SETTINGS_INVALIDATE } from './shared';

// The server's own rule (internal #118): Basic auth splits user:password at the
// first colon, so a colon (or a control character) could never sign in.
// eslint-disable-next-line no-control-regex
const USERNAME_OK = /^[^:\u0000-\u001f\u007f]+$/;

const CERT_TYPES = '.pem,.crt,.cer';
const KEY_TYPES = '.pem,.key';

interface AdminForm {
  admin_username: string;
  admin_password: string;
}

/** Security page: the admin login. */
export function AdminLoginCard({ data }: { data: SettingsView }) {
  return <AdminLogin username={data.security.admin_username} />;
}

/** Security page: the SSL-Bump CA certificate. */
export function CaCertCard({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  return (
    <SectionCard title={t('security.ca_title')}>
      <Stack spacing={1}>
        <Hint>{t('security.ca_summary')}</Hint>
        <MoreDetails>
          <Hint>{t('security.ca_hint')}</Hint>
        </MoreDetails>
        {data.security.ca_cert ? (
          <Hint>
            <Trans
              t={t}
              i18nKey="security.ca_current"
              values={{ subject: data.security.ca_cert.subject ?? '' }}
              components={RICH}
            />
            <br />
            {t('security.ca_expires', { expires: data.security.ca_cert.expires ?? '' })}
            <br />
            <code style={{ fontSize: '0.75em', wordBreak: 'break-all' }}>
              {data.security.ca_cert.fingerprint}
            </code>
          </Hint>
        ) : (
          <Hint>
            <Trans t={t} i18nKey="security.ca_missing" components={RICH} />
          </Hint>
        )}
        <div>
          <Button variant="contained" href="/ca-cert">
            {t('security.ca_download')}
          </Button>
        </div>
        <RegenerateCa />
        <UploadCa />
        <Hint>
          <Trans t={t} i18nKey="security.restart_hint" components={RICH} />
        </Hint>
      </Stack>
    </SectionCard>
  );
}

function AdminLogin({ username }: { username: string }) {
  const { t } = useTranslation('settings');
  const form = useForm<AdminForm>({
    defaultValues: { admin_username: username, admin_password: '' },
  });
  const fieldErrors = useServerFieldErrors(form.setError, ['admin_username', 'admin_password']);
  const save = useActionMutation({
    mutationFn: settingsApi.saveAdmin,
    invalidate: SETTINGS_INVALIDATE,
    onSuccess: (result) => {
      form.reset({ admin_username: result.admin_username, admin_password: '' });
      // The session info shows the new name straight away.
      useAuthStore.setState({ username: result.admin_username });
    },
    onError: fieldErrors,
  });
  return (
    <SectionCard title={t('security.admin_title')}>
      <Stack
        component="form"
        aria-label={t('security.admin_title')}
        direction={{ xs: 'column', md: 'row' }}
        spacing={1}
        noValidate
        onSubmit={(e) =>
          void form.handleSubmit((values) => {
            save.mutate(values);
          })(e)
        }
      >
        <RhfTextField
          control={form.control}
          name="admin_username"
          label={t('security.username')}
          autoComplete="username"
          rules={{
            required: t('security.username_invalid'),
            pattern: { value: USERNAME_OK, message: t('security.username_invalid') },
          }}
        />
        <RhfTextField
          control={form.control}
          name="admin_password"
          type="password"
          label={t('security.password')}
          autoComplete="new-password"
          sx={{ minWidth: 260 }}
        />
        <div>
          <BusyButton
            type="submit"
            variant="contained"
            busy={save.isPending}
            busyLabel={t('security.saving')}
          >
            {t('security.save')}
          </BusyButton>
        </div>
      </Stack>
      <Hint sx={{ mt: 1 }}>{t('security.password_hint')}</Hint>
    </SectionCard>
  );
}

function RegenerateCa() {
  const { t } = useTranslation('settings');
  const confirm = useConfirm();
  const [org, setOrg] = useState('OptiGate');
  const [commonName, setCommonName] = useState('OptiGate CA');
  const regenerate = useActionMutation({
    mutationFn: settingsApi.regenerateCa,
    invalidate: SETTINGS_INVALIDATE,
  });
  return (
    <RememberedAccordion id="settings-ca-regenerate" title={t('security.regenerate_title')}>
      <Stack
        component="form"
        aria-label={t('security.regenerate_title')}
        direction={{ xs: 'column', md: 'row' }}
        spacing={1}
        onSubmit={async (e) => {
          e.preventDefault();
          const ok = await confirm({
            body: t('security.ca_confirm'),
            confirmLabel: t('security.ca_confirm_label'),
          });
          if (ok) regenerate.mutate({ ca_org: org, ca_common_name: commonName });
        }}
      >
        <TextField
          label={t('security.org')}
          value={org}
          onChange={(e) => {
            setOrg(e.target.value);
          }}
        />
        <TextField
          label={t('security.common_name')}
          value={commonName}
          onChange={(e) => {
            setCommonName(e.target.value);
          }}
        />
        <div>
          <BusyButton
            type="submit"
            variant="contained"
            color="error"
            busy={regenerate.isPending}
            busyLabel={t('security.regenerating')}
          >
            {t('security.regenerate')}
          </BusyButton>
        </div>
      </Stack>
    </RememberedAccordion>
  );
}

function UploadCa() {
  const { t } = useTranslation('settings');
  const confirm = useConfirm();
  const [cert, setCert] = useState<File | null>(null);
  const [key, setKey] = useState<File | null>(null);
  const upload = useActionMutation({
    mutationFn: settingsApi.uploadCa,
    invalidate: SETTINGS_INVALIDATE,
    onSuccess: () => {
      setCert(null);
      setKey(null);
    },
  });
  return (
    <RememberedAccordion id="settings-ca-upload" title={t('security.upload_title')}>
      <Stack
        component="form"
        aria-label={t('security.upload_title')}
        spacing={1}
        onSubmit={async (e) => {
          e.preventDefault();
          if (!cert || !key) return;
          const ok = await confirm({
            body: t('security.ca_confirm'),
            confirmLabel: t('security.ca_confirm_label'),
          });
          if (ok) upload.mutate({ cert, key });
        }}
      >
        <Hint>{t('security.upload_hint')}</Hint>
        <FileField
          label={t('security.cert_file')}
          accept={CERT_TYPES}
          file={cert}
          onChange={setCert}
        />
        <FileField label={t('security.key_file')} accept={KEY_TYPES} file={key} onChange={setKey} />
        <div>
          <BusyButton
            type="submit"
            variant="contained"
            color="error"
            disabled={!cert || !key}
            busy={upload.isPending}
            busyLabel={t('security.uploading')}
          >
            {t('security.upload')}
          </BusyButton>
        </div>
      </Stack>
    </RememberedAccordion>
  );
}
