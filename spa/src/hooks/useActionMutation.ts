import { type QueryKey, useMutation, useQueryClient } from '@tanstack/react-query';

import { metaKeys } from '@/api/endpoints/meta';
import type { ApiError } from '@/api/errors';
import type { NoticeResponse } from '@/api/types';
import { pushNotice } from '@/stores/noticeStore';

interface Options<TVars, TResult extends NoticeResponse> {
  mutationFn: (vars: TVars) => Promise<TResult>;
  /** Queries to refetch afterwards (success or failure: a failure can mean
   *  the page is out of date). The nav badges (meta) always refresh. */
  invalidate?: QueryKey[];
  onSuccess?: (result: TResult, vars: TVars) => void | Promise<void>;
  /** Return true when a form showed the error itself (field error). */
  onError?: (error: ApiError, vars: TVars) => boolean;
}

/** The standard way every page runs an action: call the API, toast the
 *  server's notice, refresh affected queries. (The Axios interceptor has
 *  already turned every failure into an ApiError.) */
export function useActionMutation<TVars, TResult extends NoticeResponse = NoticeResponse>(
  options: Options<TVars, TResult>,
) {
  const queryClient = useQueryClient();
  return useMutation<TResult, ApiError, TVars>({
    mutationFn: options.mutationFn,
    onSuccess: async (result, vars) => {
      pushNotice(result.notice);
      await options.onSuccess?.(result, vars);
    },
    onError: (error, vars) => {
      const handled = options.onError?.(error, vars) ?? false;
      if (!handled) {
        pushNotice({ code: error.code, text: error.message, params: error.params, level: 'error' });
      }
    },
    onSettled: async () => {
      await Promise.all(
        [...(options.invalidate ?? []), metaKeys.all].map((queryKey) =>
          queryClient.invalidateQueries({ queryKey }),
        ),
      );
    },
  });
}
