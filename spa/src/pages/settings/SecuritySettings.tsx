import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { Trans, useTranslation } from 'react-i18next';

import { type SettingsView, settingsApi } from '@/api/endpoints/settings';
import { useAuthStore } from '@/auth/authStore';
import { AtHomeOnly } from '@/components/AtHomeOnly';
import { BusyButton } from '@/components/BusyButton';
import { FileField } from '@/components/FileField';
import { MoreDetails } from '@/components/MoreDetails';
import { RhfTextField } from '@/components/form/RhfTextField';
import { RememberedAccordion } from '@/components/RememberedAccordion';
import { Hint } from '@/components/SectionCard';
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
  /** Asked for every change, on top of the session (internal #463). */
  current_password: string;
}

/** Asked for every CA change: a CA whose key is known decrypts every device's HTTPS. */
function CaAdminPassword({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  const { t } = useTranslation('settings');
  return (
    <TextField
      type="password"
      label={t('security.ca_admin_password')}
      helperText={t('security.ca_admin_password_hint')}
      autoComplete="current-password"
      value={value}
      onChange={(e) => {
        onChange(e.target.value);
      }}
      sx={{ minWidth: 220 }}
    />
  );
}

/** The certificate devices trust, so OptiGate can look inside a site's traffic. */
export function CertificateSetting({ data }: { data: SettingsView }) {
  const { t } = useTranslation('settings');
  return (
    <AtHomeOnly>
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
      <RegenerateCa />
      <UploadCa />
      <Hint>
        <Trans t={t} i18nKey="security.restart_hint" components={RICH} />
      </Hint>
    </AtHomeOnly>
  );
}

/** The admin's name and password. */
export function SignInSetting({ username }: { username: string }) {
  const { t } = useTranslation('settings');
  const form = useForm<AdminForm>({
    defaultValues: { admin_username: username, admin_password: '', current_password: '' },
  });
  const fieldErrors = useServerFieldErrors(form.setError, [
    'admin_username',
    'admin_password',
    'current_password',
  ]);
  const save = useActionMutation({
    mutationFn: settingsApi.saveAdmin,
    invalidate: SETTINGS_INVALIDATE,
    onSuccess: (result) => {
      form.reset({
        admin_username: result.admin_username,
        admin_password: '',
        current_password: '',
      });
      // The session info shows the new name straight away.
      useAuthStore.setState({ username: result.admin_username });
    },
    onError: fieldErrors,
  });
  return (
    <AtHomeOnly>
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
        <RhfTextField
          control={form.control}
          name="current_password"
          type="password"
          label={t('security.current_password')}
          autoComplete="current-password"
          rules={{ required: t('security.current_password_required') }}
          sx={{ minWidth: 220 }}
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
    </AtHomeOnly>
  );
}

function RegenerateCa() {
  const { t } = useTranslation('settings');
  const confirm = useConfirm();
  const [org, setOrg] = useState('OptiGate');
  const [commonName, setCommonName] = useState('OptiGate CA');
  const [adminPassword, setAdminPassword] = useState('');
  const regenerate = useActionMutation({
    mutationFn: settingsApi.regenerateCa,
    invalidate: SETTINGS_INVALIDATE,
    onSuccess: () => {
      setAdminPassword('');
    },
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
          if (ok)
            regenerate.mutate({
              ca_org: org,
              ca_common_name: commonName,
              admin_password: adminPassword,
            });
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
        <CaAdminPassword value={adminPassword} onChange={setAdminPassword} />
        <div>
          <BusyButton
            type="submit"
            variant="contained"
            color="error"
            disabled={!adminPassword}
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
  const [adminPassword, setAdminPassword] = useState('');
  const upload = useActionMutation({
    mutationFn: settingsApi.uploadCa,
    invalidate: SETTINGS_INVALIDATE,
    onSuccess: () => {
      setCert(null);
      setKey(null);
      setAdminPassword('');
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
          if (!cert || !key || !adminPassword) return;
          const ok = await confirm({
            body: t('security.ca_confirm'),
            confirmLabel: t('security.ca_confirm_label'),
          });
          if (ok) upload.mutate({ cert, key, adminPassword });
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
        <CaAdminPassword value={adminPassword} onChange={setAdminPassword} />
        <div>
          <BusyButton
            type="submit"
            variant="contained"
            color="error"
            disabled={!cert || !key || !adminPassword}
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
