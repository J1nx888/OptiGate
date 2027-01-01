import { useConfirm } from '@/hooks/useConfirm';

import type { TwitchBroadcast } from './api';
import { useTwitchText } from './text';

/** The names of the blocked categories a broadcast's stream showed. */
export function blockedCategories(broadcast: TwitchBroadcast): string[] {
  return broadcast.categories.filter((category) => category.blocked).map(({ name }) => name);
}

/** Whether a parent goes ahead with approving these broadcasts, asking
 *  first about any whose stream showed a blocked category (design
 *  "Blocked-category warning"). */
export function useConfirmBlockedCategories() {
  const t = useTwitchText();
  const confirm = useConfirm();
  return async (broadcasts: TwitchBroadcast[]): Promise<boolean> => {
    const flagged = broadcasts.filter((broadcast) => blockedCategories(broadcast).length > 0);
    if (flagged.length === 0) return true;
    return confirm({
      title: t('broadcasts.confirm_blocked_title'),
      body: t('broadcasts.confirm_blocked', { count: flagged.length }),
      points: flagged.map((broadcast) =>
        t('broadcasts.confirm_blocked_line', {
          title: broadcast.title,
          categories: blockedCategories(broadcast).join(', '),
        }),
      ),
      confirmLabel: t('broadcasts.confirm_blocked_ok'),
    });
  };
}
