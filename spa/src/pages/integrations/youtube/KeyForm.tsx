import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { youtubeApi, youtubeKeys } from '@/api/endpoints/youtube';
import { AppLink } from '@/components/AppLink';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';

/** The write-only API key field, with the link to the instructions page.
 *  Used on the setup card and in the settings card. */
export function KeyForm({ keySet }: { keySet: boolean }) {
  const { t } = useTranslation('integrations');
  const [key, setKey] = useState('');
  const invalidate = [youtubeKeys.view, youtubeKeys.usage];
  const saveKey = useActionMutation({
    mutationFn: youtubeApi.setKey,
    invalidate,
    onSuccess: () => {
      setKey('');
    },
  });
  const clearKey = useActionMutation({ mutationFn: youtubeApi.clearKey, invalidate });
  return (
    <>
      <Stack
        component="form"
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        onSubmit={(e) => {
          e.preventDefault();
          saveKey.mutate(key);
        }}
      >
        <TextField
          size="small"
          type="password"
          autoComplete="off"
          label={t('youtube.settings.key')}
          value={key}
          onChange={(e) => {
            setKey(e.target.value);
          }}
          sx={{ flexGrow: 1 }}
        />
        <Button type="submit" variant="contained" disabled={!key.trim() || saveKey.isPending}>
          {t('youtube.settings.save_key')}
        </Button>
        {keySet && (
          <Button
            color="error"
            disabled={clearKey.isPending}
            onClick={() => {
              clearKey.mutate();
            }}
          >
            {t('youtube.settings.remove_key')}
          </Button>
        )}
      </Stack>
      <Hint>
        {t('youtube.settings.key_hint')}{' '}
        <AppLink to="/integrations/youtube/api-key">{t('youtube.settings.key_help_link')}</AppLink>
      </Hint>
    </>
  );
}
