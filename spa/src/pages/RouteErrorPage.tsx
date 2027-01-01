import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { useRouteError } from 'react-router';

import { takeReload } from '@/pageFiles';

/** Shown when a page throws while rendering or its files fail to load.
 *  Missing files reload the tab by itself first, which gets the version the
 *  dashboard was updated to. Details go to the console only. */
export function RouteErrorPage() {
  const { t } = useTranslation();
  const error = useRouteError();
  useEffect(() => {
    console.error(error);
    if (takeReload(error)) window.location.reload();
  }, [error]);
  return (
    <Stack spacing={2} sx={{ p: 3, maxWidth: 560 }}>
      <Typography variant="h5" component="h1">
        {t('route_error.title')}
      </Typography>
      <Typography>{t('route_error.body')}</Typography>
      <Button
        variant="contained"
        sx={{ alignSelf: 'flex-start' }}
        onClick={() => {
          window.location.reload();
        }}
      >
        {t('route_error.reload')}
      </Button>
    </Stack>
  );
}
