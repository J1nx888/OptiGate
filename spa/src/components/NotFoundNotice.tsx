import Alert from '@mui/material/Alert';
import type { UseQueryResult } from '@tanstack/react-query';

import { ApiError } from '@/api/errors';
import { useServerText } from '@/i18n/useServerText';

import { AppLink } from './AppLink';
import { isNotFound } from './notFound';

/** A detail query that 404'd: its message and a link back to the list,
 *  instead of the classic flash-redirect (D14-2). */
export function NotFoundNotice({
  query,
  listPath,
  listLabel,
}: {
  query: UseQueryResult;
  listPath: string;
  listLabel: string;
}) {
  const serverText = useServerText();
  if (!isNotFound(query)) return null;
  return (
    <Alert severity="warning" action={<AppLink to={listPath}>{listLabel}</AppLink>}>
      {serverText(ApiError.from(query.error))}
    </Alert>
  );
}
