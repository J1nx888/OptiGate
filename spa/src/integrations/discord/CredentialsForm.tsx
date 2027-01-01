import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';

import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { discordApi, discordKeys } from './api';
import { useDiscordText } from './text';

/** The application's Client ID and secret, for the servers a child is
 *  already in. Write-only: the fields start empty, and pasting new ones
 *  replaces the old. */
export function CredentialsForm({ set }: { set: boolean }) {
  const t = useDiscordText();
  const confirm = useConfirm();
  const [clientId, setClientId] = useState('');
  const [secret, setSecret] = useState('');
  const invalidate = [discordKeys.view];
  const save = useActionMutation({
    mutationFn: discordApi.setCredentials,
    invalidate,
    onSuccess: () => {
      setClientId('');
      setSecret('');
    },
  });
  const remove = useActionMutation({ mutationFn: discordApi.removeCredentials, invalidate });
  const askRemove = async () => {
    const ok = await confirm({
      title: t('setup.remove_credentials_title'),
      body: t('setup.remove_credentials_body'),
      confirmLabel: t('setup.remove'),
      destructive: true,
    });
    if (ok) remove.mutate();
  };
  return (
    <Stack spacing={1} sx={{ mt: 1, alignItems: 'flex-start' }}>
      <Hint>{t('setup.hint')}</Hint>
      <Stack
        component="form"
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        sx={{ width: '100%' }}
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate({ client_id: clientId, client_secret: secret });
        }}
      >
        <TextField
          size="small"
          autoComplete="off"
          label={t('setup.client_id')}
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
          label={t('setup.client_secret')}
          value={secret}
          onChange={(e) => {
            setSecret(e.target.value);
          }}
          sx={{ flexGrow: 1 }}
        />
        <Button
          type="submit"
          variant="contained"
          disabled={!clientId.trim() || !secret.trim() || save.isPending}
        >
          {t('setup.save')}
        </Button>
      </Stack>
      {set && (
        <Button
          size="small"
          color="error"
          disabled={remove.isPending}
          onClick={() => void askRemove()}
        >
          {t('setup.remove_credentials')}
        </Button>
      )}
    </Stack>
  );
}
