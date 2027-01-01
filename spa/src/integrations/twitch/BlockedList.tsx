import { useActionMutation } from '@/hooks/useActionMutation';
import { BlockedFold } from '@/pages/integrations/layout/BlockedFold';

import { twitchApi, type TwitchBlocked, twitchKeys } from './api';
import { CategorySearch } from './CategorySearch';
import { useTwitchText } from './text';

/** The household block list: channels nobody can play or ask for, and
 *  categories whose streams play for nobody. */
export function BlockedList({
  blocked,
  canSearch,
}: {
  blocked: TwitchBlocked[];
  canSearch: boolean;
}) {
  const t = useTwitchText();
  const unblock = useActionMutation({
    mutationFn: twitchApi.unblock,
    invalidate: [twitchKeys.view],
  });
  return (
    <BlockedFold
      hint={t('blocked.hint')}
      integration="twitch"
      blocked={blocked}
      detail={(item) => t(`blocked.kind.${item.kind}`)}
      busy={unblock.isPending}
      onUnblock={(item) => {
        unblock.mutate({ kind: item.kind, target_id: item.target_id });
      }}
    >
      <CategorySearch canSearch={canSearch} />
    </BlockedFold>
  );
}
