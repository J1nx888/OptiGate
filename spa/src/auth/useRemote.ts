import { useMetaQuery } from '@/api/endpoints/meta';

import { useAuthStore } from './authStore';

/** True while signed in from an admin phone that is away from home now
 *  (internal #247). /meta refreshes every 30 seconds, so coming home lifts the
 *  greyed-out actions without a reload; until it first answers, the
 *  sign-in's own answer stands. */
export function useRemote(): boolean {
  const fromSession = useAuthStore((s) => s.remote);
  const fromMeta = useMetaQuery().data?.remote;
  return fromMeta ?? fromSession;
}
