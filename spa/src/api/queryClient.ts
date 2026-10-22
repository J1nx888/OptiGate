import { QueryClient } from '@tanstack/react-query';

import { ApiError } from './errors';

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // An admin tool showing a child's live allow/block state: data is
      // considered stale quickly and refreshed when the tab regains focus
      // (the legacy pages were always rendered fresh; see _no_store_html).
      staleTime: 10_000,
      refetchOnWindowFocus: true,
      // Never retry a client error (4xx); retry a network/server error twice.
      retry: (failureCount, error) =>
        !(error instanceof ApiError && error.status >= 400 && error.status < 500) &&
        failureCount < 2,
    },
    mutations: { retry: false },
  },
});
