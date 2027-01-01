import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';

import { useActionMutation } from '@/hooks/useActionMutation';

import { discordApi, discordKeys } from './api';
import { useDiscordText } from './text';

/** The application's bot token, which names a server known only by its id.
 *  Write-only, like the Client secret. */
export function BotTokenForm({ set }: { set: boolean }) {
  const t = useDiscordText();
  const [token, setToken] = useState('');
  const invalidate = [discordKeys.view];
  const save = useActionMutation({
    mutationFn: discordApi.setBotToken,
    invalidate,
    onSuccess: () => {
      setToken('');
    },
  });
  const remove = useActionMutation({ mutationFn: discordApi.removeBotToken, invalidate });
  return (
    <Stack spacing={1} sx={{ mt: 1, alignItems: 'flex-start' }}>
      <Stack
        component="form"
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        sx={{ width: '100%' }}
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate(token);
        }}
      >
        <TextField
          size="small"
          type="password"
          autoComplete="off"
          label={t('setup.bot_token')}
          value={token}
          onChange={(e) => {
            setToken(e.target.value);
          }}
          sx={{ flexGrow: 1 }}
        />
        <Button type="submit" variant="contained" disabled={!token.trim() || save.isPending}>
          {t('setup.save_and_check')}
        </Button>
      </Stack>
      {set && (
        <Button
          size="small"
          color="error"
          disabled={remove.isPending}
          onClick={() => {
            remove.mutate();
          }}
        >
          {t('setup.remove_bot_token')}
        </Button>
      )}
    </Stack>
  );
}
