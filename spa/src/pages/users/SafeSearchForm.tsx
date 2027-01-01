import Button from '@mui/material/Button';
import MenuItem from '@mui/material/MenuItem';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useTranslation } from 'react-i18next';

import { type SafeSearchChoice, type UserDetail, userKeys, usersApi } from '@/api/endpoints/users';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useStateWhile } from '@/hooks/useStateWhile';

const CHOICES: SafeSearchChoice[] = ['inherit', 'on', 'off'];

/** Changes a person's safe search: like everyone, or always on or off on
 *  their devices. */
export function SafeSearchForm({
  userId,
  name,
  safesearch,
}: {
  userId: number;
  name: string;
  safesearch: UserDetail['safesearch'];
}) {
  const { t } = useTranslation('users');
  const [choice, setChoice] = useStateWhile(safesearch.choice, safesearch.choice);
  const save = useActionMutation({
    mutationFn: usersApi.setSafeSearch,
    invalidate: [userKeys.detail(userId)],
  });
  return (
    <>
      <Hint>{t('safesearch.hint', { name })}</Hint>
      <Stack
        component="form"
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        sx={{ my: 1 }}
        aria-label={t('safesearch.title')}
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate({ id: userId, safesearch: choice });
        }}
      >
        <TextField
          select
          size="small"
          label={t('safesearch.label')}
          value={choice}
          onChange={(e) => {
            setChoice(e.target.value as SafeSearchChoice);
          }}
          sx={{ minWidth: 260 }}
        >
          {CHOICES.map((value) => (
            <MenuItem key={value} value={value}>
              {t(`safesearch.choices.${value}`)}
            </MenuItem>
          ))}
        </TextField>
        <Button type="submit" variant="contained" disabled={save.isPending}>
          {t('safesearch.save')}
        </Button>
      </Stack>
      <Hint>
        {safesearch.household_enabled
          ? t('safesearch.household_on')
          : t('safesearch.household_off')}
      </Hint>
    </>
  );
}
