import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import type { UseQueryResult } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { ApiError } from '@/api/errors';
import { useServerText } from '@/i18n/useServerText';

import { FullPageSpinner } from './FullPageSpinner';

/** Loading / error / content for one query. A refresh that fails leaves
 *  what is loaded, and anything typed in it, under the error. */
export function QueryState<T>({
  query,
  children,
}: {
  query: UseQueryResult<T>;
  children: (data: T) => ReactNode;
}) {
  const { t } = useTranslation();
  const serverText = useServerText();
  if (query.isPending) return <FullPageSpinner />;
  return (
    <>
      {query.isError && (
        <Alert
          severity="error"
          sx={{ mb: query.data === undefined ? 0 : 2 }}
          action={
            <Button color="inherit" size="small" onClick={() => void query.refetch()}>
              {t('actions.retry')}
            </Button>
          }
        >
          {serverText(ApiError.from(query.error))}
        </Alert>
      )}
      {query.data !== undefined && children(query.data)}
    </>
  );
}
