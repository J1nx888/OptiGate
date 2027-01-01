import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';

import { AppLink } from '@/components/AppLink';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { twitchApi, twitchKeys } from './api';
import { useTwitchText } from './text';

/** The write-only Client ID and secret, Test connection and Remove. On
 *  the setup card and in the settings card. Neither value is ever shown:
 *  the fields start empty, and replacing the pair is pasting a new one. */
export function CredentialsForm({ set, enabled }: { set: boolean; enabled: boolean }) {
  const t = useTwitchText();
  const confirm = useConfirm();
  const [clientId, setClientId] = useState('');
  const [secret, setSecret] = useState('');
  const invalidate = [twitchKeys.view];
  const save = useActionMutation({
    mutationFn: twitchApi.setCredentials,
    invalidate,
    onSuccess: () => {
      setClientId('');
      setSecret('');
    },
  });
  const test = useActionMutation({ mutationFn: twitchApi.testCredentials, invalidate });
  const remove = useActionMutation({ mutationFn: twitchApi.removeCredentials, invalidate });
  const askRemove = async () => {
    const ok = await confirm({
      title: t('settings.remove_title'),
      body: t('settings.remove_body'),
      ...(enabled ? { points: [t('settings.remove_while_on')] } : {}),
      confirmLabel: t('settings.remove'),
      destructive: true,
    });
    if (ok) remove.mutate();
  };
  const busy = save.isPending || test.isPending || remove.isPending;
  return (
    <Stack spacing={1.5}>
      <Stack
        component="form"
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate({ client_id: clientId, client_secret: secret });
        }}
      >
        <TextField
          size="small"
          autoComplete="off"
          label={t('settings.client_id')}
          value={clientId}
          onChange={(e) => {
            setClientId(e.target.value);
          }}
          sx={{ flexGrow: 1 }}
        />
        <TextField
          size="small"
          type="password"
          autoComplete="off"
          label={t('settings.client_secret')}
          value={secret}
          onChange={(e) => {
            setSecret(e.target.value);
          }}
          sx={{ flexGrow: 1 }}
        />
        <Button
          type="submit"
          variant="contained"
          disabled={!clientId.trim() || !secret.trim() || busy}
        >
          {t('settings.save')}
        </Button>
      </Stack>
      {set && (
        <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
          <Button
            variant="outlined"
            disabled={busy}
            onClick={() => {
              test.mutate();
            }}
          >
            {t('settings.test')}
          </Button>
          <Button color="error" disabled={busy} onClick={() => void askRemove()}>
            {t('settings.remove')}
          </Button>
        </Stack>
      )}
      <Hint>
        {t('settings.secret_hint')}{' '}
        <AppLink to="/integrations/twitch/setup">{t('settings.help_link')}</AppLink>
      </Hint>
    </Stack>
  );
}
