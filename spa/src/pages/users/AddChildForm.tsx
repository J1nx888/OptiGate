import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import { lookupKeys } from '@/api/endpoints/lookups';
import { type NewUser, userKeys, usersApi } from '@/api/endpoints/users';
import { RhfTextField } from '@/components/form/RhfTextField';
import { Hint } from '@/components/SectionCard';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

/** What the server takes as a sign-in name (services/users.py). */
const SIGN_IN_NAME = /^[A-Za-z0-9_.-]+$/;

/** A child's name, and what they sign in with on a new device. */
export function AddChildForm({ onAdded }: { onAdded: () => void }) {
  const { t } = useTranslation('users');
  const form = useForm<NewUser>({
    defaultValues: { username: '', display_name: '', password: '' },
  });
  const fieldErrors = useServerFieldErrors(form.setError, ['username', 'display_name', 'password']);
  const add = useActionMutation({
    mutationFn: usersApi.create,
    invalidate: [userKeys.all, lookupKeys.entities],
    onSuccess: onAdded,
    onError: fieldErrors,
  });
  return (
    <Stack
      component="form"
      spacing={2}
      noValidate
      aria-label={t('add.title')}
      onSubmit={(e) =>
        void form.handleSubmit((values) => {
          add.mutate(values);
        })(e)
      }
    >
      <Stack direction={{ xs: 'column', sm: 'row' }} spacing={2} useFlexGap>
        <RhfTextField
          control={form.control}
          name="display_name"
          size="small"
          fullWidth
          label={t('add.name')}
          placeholder={t('add.name_placeholder')}
          autoComplete="off"
          rules={{ validate: (name) => name.trim() !== '' || t('add.name_required') }}
        />
        <RhfTextField
          control={form.control}
          name="username"
          size="small"
          fullWidth
          label={t('form.sign_in_name')}
          placeholder={t('add.sign_in_name_placeholder')}
          autoComplete="off"
          rules={{
            required: t('add.sign_in_name_required'),
            pattern: { value: SIGN_IN_NAME, message: t('add.sign_in_name_rule') },
          }}
        />
        <RhfTextField
          control={form.control}
          name="password"
          size="small"
          fullWidth
          type="password"
          label={t('add.password')}
          autoComplete="new-password"
          rules={{ required: t('add.password_required') }}
        />
      </Stack>
      <Hint>{t('add.hint')}</Hint>
      <div>
        <Button type="submit" variant="contained" size="small" disabled={add.isPending}>
          {t('add.submit')}
        </Button>
      </div>
    </Stack>
  );
}
