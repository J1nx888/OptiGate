import Link from '@mui/material/Link';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';
import { Link as RouterLink } from 'react-router';

/** An SPA path no route matches (inside the shell, so navigation stays). */
export function NotFoundPage() {
  const { t } = useTranslation();
  return (
    <Stack spacing={2}>
      <Typography variant="h5" component="h1">
        {t('not_found.title')}
      </Typography>
      <Typography>{t('not_found.body')}</Typography>
      <Link component={RouterLink} to="/report">
        {t('not_found.home')}
      </Link>
    </Stack>
  );
}
