import type { UseQueryResult } from '@tanstack/react-query';

import { ApiError } from '@/api/errors';

/** The query failed with a 404 (the record was deleted). */
export function isNotFound(query: UseQueryResult): boolean {
  return query.isError && ApiError.from(query.error).status === 404;
}
