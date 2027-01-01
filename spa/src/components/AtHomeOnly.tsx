import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { useRemote } from '@/auth/useRemote';

/** Says why an action is greyed out away from home; nothing at home. */
export function AtHomeOnlyNote() {
  const { t } = useTranslation('auth');
  const remote = useRemote();
  if (!remote) return null;
  return (
    <Alert severity="info" variant="outlined">
      {t('remote.at_home_only')}
    </Alert>
  );
}

/** Greys out and disables every control inside while away from home: the
 *  server refuses these actions there (webapi/remote_policy.py). Text
 *  stays readable. */
export function AtHomeOnly({ children }: { children: ReactNode }) {
  const remote = useRemote();
  if (!remote) return <>{children}</>;
  return (
    <>
      <AtHomeOnlyNote />
      <Box
        component="fieldset"
        disabled
        sx={{ border: 0, p: 0, m: 0, minWidth: 0, opacity: 0.6, display: 'grid', gap: 1.5 }}
      >
        {children}
      </Box>
    </>
  );
}
