import { useMutation, useQueryClient } from '@tanstack/react-query';

import type { ApiError } from '@/api/errors';
import type { NoticeResponse } from '@/api/types';
import { pushNotice } from '@/stores/noticeStore';

import { twitchApi, twitchKeys } from './api';

/** Ask Twitch for the newest past broadcasts: one channel's when its
 *  panel opens, or every channel's (Refresh now). `quiet` leaves out the
 *  success notice, which opening a panel would otherwise show every time;
 *  a failure is always shown. */
export function useRefreshBroadcasts({ quiet = true }: { quiet?: boolean } = {}) {
  const queryClient = useQueryClient();
  return useMutation<NoticeResponse, ApiError, string | undefined>({
    mutationFn: twitchApi.refreshBroadcasts,
    onSuccess: (result) => {
      if (!quiet) pushNotice(result.notice);
    },
    onError: (error) => {
      pushNotice({ code: error.code, text: error.message, params: error.params, level: 'error' });
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: twitchKeys.broadcasts }),
  });
}
