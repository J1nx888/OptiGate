import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import type { UseQueryResult } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import { ApiError } from '@/api/errors';
import { useServerText } from '@/i18n/useServerText';

import { FullPageSpinner } from './FullPageSpinner';

/** Loading / error / content for one query. */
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
  if (query.isError) {
    const error = ApiError.from(query.error);
    return (
      <Alert
        severity="error"
        action={
          <Button color="inherit" size="small" onClick={() => void query.refetch()}>
            {t('actions.retry')}
          </Button>
        }
      >
        {serverText(error)}
      </Alert>
    );
  }
  return <>{children(query.data)}</>;
}
