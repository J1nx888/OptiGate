import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import { useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';

import { usersApi } from '@/api/endpoints/users';
import { RhfTextField } from '@/components/form/RhfTextField';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useServerFieldErrors } from '@/hooks/useServerFieldErrors';

/** A new password for the sign-in page a new device shows. */
export function ChangePassword({ userId }: { userId: number }) {
  const { t } = useTranslation('users');
  const form = useForm<{ password: string }>({ defaultValues: { password: '' } });
  const fieldErrors = useServerFieldErrors(form.setError, ['password']);
  const save = useActionMutation({
    mutationFn: usersApi.setPassword,
    onSuccess: () => {
      form.reset({ password: '' });
    },
    onError: fieldErrors,
  });
  return (
    <Stack
      component="form"
      direction={{ xs: 'column', sm: 'row' }}
      spacing={1}
      noValidate
      aria-label={t('password.title')}
      onSubmit={(e) =>
        void form.handleSubmit((v) => {
          save.mutate({ id: userId, password: v.password });
        })(e)
      }
    >
      <RhfTextField
        control={form.control}
        name="password"
        type="password"
        size="small"
        autoComplete="new-password"
        label={t('password.label')}
        rules={{ required: t('form.required') }}
      />
      <Button type="submit" variant="contained" disabled={save.isPending}>
        {t('password.submit')}
      </Button>
    </Stack>
  );
}
