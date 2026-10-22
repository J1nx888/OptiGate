import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Card from '@mui/material/Card';
import CardContent from '@mui/material/CardContent';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import Typography from '@mui/material/Typography';
import { useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { Navigate, useNavigate, useSearchParams } from 'react-router';

import { authKeys, type LoginInput, useLoginMutation } from '@/api/endpoints/auth';
import { ApiError } from '@/api/errors';
import { useServerText } from '@/i18n/useServerText';
import { BrandMark } from '@/components/BrandMark';

import { useAuthStore } from './authStore';
import { safeNext } from './safeNext';

export function LoginPage() {
  const { t } = useTranslation('auth');
  const serverText = useServerText();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const queryClient = useQueryClient();
  const status = useAuthStore((s) => s.status);
  const setSession = useAuthStore((s) => s.setSession);
  const loginMutation = useLoginMutation();
  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<LoginInput>({ defaultValues: { username: '', password: '' } });

  // MUI's TextField puts `ref` on its root <div>; React Hook Form's ref
  // must reach the <input> (focus-on-error), hence inputRef below.
  const usernameField = register('username', { required: true });
  const passwordField = register('password', { required: true });

  const title = t('title');
  useEffect(() => {
    document.title = title;
  }, [title]);

  const next = safeNext(params.get('next'));
  if (status === 'signed_in') return <Navigate to={next} replace />;

  const onSubmit = async (values: LoginInput) => {
    let session;
    try {
      session = await loginMutation.mutateAsync(values);
    } catch {
      return; // shown below from loginMutation.error
    }
    setSession(session);
    queryClient.setQueryData(authKeys.session, session);
    await navigate(next, { replace: true });
  };

  const failure = loginMutation.error ? ApiError.from(loginMutation.error) : null;

  return (
    <Box sx={{ display: 'grid', placeItems: 'center', minHeight: '100vh', px: 2 }}>
      <Card sx={{ width: '100%', maxWidth: 380 }}>
        <CardContent>
          <Stack
            component="form"
            spacing={2}
            noValidate
            onSubmit={(event) => void handleSubmit(onSubmit)(event)}
          >
            <Stack spacing={1} sx={{ alignItems: 'center' }}>
              <BrandMark size={72} />
              <Typography variant="h5" component="h1">
                {t('title')}
              </Typography>
            </Stack>
            {failure && <Alert severity="error">{serverText(failure)}</Alert>}
            <TextField
              label={t('username')}
              autoComplete="username"
              error={Boolean(errors.username)}
              helperText={errors.username ? t('required') : undefined}
              name={usernameField.name}
              onChange={(e) => void usernameField.onChange(e)}
              onBlur={(e) => void usernameField.onBlur(e)}
              inputRef={usernameField.ref}
            />
            <TextField
              label={t('password')}
              type="password"
              autoComplete="current-password"
              error={Boolean(errors.password)}
              helperText={errors.password ? t('required') : undefined}
              name={passwordField.name}
              onChange={(e) => void passwordField.onChange(e)}
              onBlur={(e) => void passwordField.onBlur(e)}
              inputRef={passwordField.ref}
            />
            <Button type="submit" variant="contained" disabled={isSubmitting}>
              {t('submit')}
            </Button>
          </Stack>
        </CardContent>
      </Card>
    </Box>
  );
}
