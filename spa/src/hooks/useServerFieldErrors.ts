import type { FieldValues, Path, UseFormSetError } from 'react-hook-form';

import type { ApiError } from '@/api/errors';
import { useServerText } from '@/i18n/useServerText';

/** Maps an API error that names a field onto that form field. Returns
 *  true when it did, so useActionMutation skips the toast. */
export function useServerFieldErrors<T extends FieldValues>(
  setError: UseFormSetError<T>,
  fields: readonly Path<T>[],
) {
  const serverText = useServerText();
  return (error: ApiError): boolean => {
    const field = error.field as Path<T> | undefined;
    if (!field || !fields.includes(field)) return false;
    setError(field, { type: 'server', message: serverText(error) }, { shouldFocus: true });
    return true;
  };
}
