import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  type AppPhone,
  AWAY_INVALIDATE,
  awayApi,
  type ManagedAppRelease,
} from '@/api/endpoints/awayFromHome';
import { FileField } from '@/components/FileField';
import { Hint } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { AppPhones, TooLargeFor } from './AppPhones';
import { SetupKitLinks } from './SetupKit';

const APK_TYPES = '.apk,application/vnd.android.package-archive';
const BYTES_PER_MB = 1024 * 1024;

function AppRelease({ app }: { app: ManagedAppRelease }) {
  const { t } = useTranslation('away');
  return (
    <Stack spacing={0.5}>
      <Hint>
        {t('app.version', { version: app.version_name, code: app.version_code })}{' '}
        <Timestamp value={app.uploaded_at} />
      </Hint>
      <Hint>{t('app.size', { mb: (app.size / BYTES_PER_MB).toFixed(1) })}</Hint>
      <Hint sx={{ wordBreak: 'break-all' }}>{t('app.signer', { sha256: app.signer_sha256 })}</Hint>
    </Stack>
  );
}

/** The version of the OptiGate app that managed phones install. */
export function AppUpload({ app, phones }: { app: ManagedAppRelease | null; phones: AppPhone[] }) {
  const { t } = useTranslation('away');
  const confirm = useConfirm();
  const [file, setFile] = useState<File | null>(null);
  const upload = useActionMutation({
    mutationFn: awayApi.uploadApp,
    invalidate: AWAY_INVALIDATE,
    onSuccess: () => {
      setFile(null);
    },
  });
  const remove = useActionMutation({ mutationFn: awayApi.removeApp, invalidate: AWAY_INVALIDATE });
  const busy = upload.isPending || remove.isPending;
  const askRemove = async () => {
    const ok = await confirm({
      title: t('app.remove_confirm.title'),
      body: t('app.remove_confirm.body'),
      confirmLabel: t('app.remove_confirm.confirm'),
      destructive: true,
    });
    if (ok) remove.mutate(undefined);
  };
  return (
    <Stack spacing={2} sx={{ alignItems: 'flex-start' }}>
      <Hint>{t('app.what')}</Hint>
      {app ? <AppRelease app={app} /> : <Hint>{t('app.none')}</Hint>}
      <SetupKitLinks appReady={app !== null} />
      <AppPhones phones={phones} />
      <FileField
        label={t('app.choose')}
        accept={APK_TYPES}
        file={file}
        onChange={setFile}
        disabled={busy}
      />
      {file && <TooLargeFor phones={phones} size={file.size} />}
      <Stack direction="row" spacing={1}>
        <Button
          variant="contained"
          disabled={busy || file === null}
          onClick={() => {
            if (file) upload.mutate(file);
          }}
        >
          {t('app.upload')}
        </Button>
        {app && (
          <Button color="error" disabled={busy} onClick={() => void askRemove()}>
            {t('app.remove')}
          </Button>
        )}
      </Stack>
    </Stack>
  );
}
