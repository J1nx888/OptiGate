import { useTranslation } from 'react-i18next';

import { type YouTubeBlocked, youtubeApi, youtubeKeys } from '@/api/endpoints/youtube';
import { useActionMutation } from '@/hooks/useActionMutation';

import { BlockedFold } from '../layout/BlockedFold';
import { useThingDetail } from './useThingDetail';

/** The household block list: channels and videos nobody can play, find in
 *  a search, ask for or have approved, until unblocked. */
export function BlockedList({ blocked }: { blocked: YouTubeBlocked[] }) {
  const { t } = useTranslation('integrations');
  const detail = useThingDetail();
  const unblock = useActionMutation({
    mutationFn: youtubeApi.unblock,
    invalidate: [youtubeKeys.view],
  });
  return (
    <BlockedFold
      hint={t('youtube.blocked.hint')}
      integration="youtube"
      blocked={blocked}
      detail={detail}
      busy={unblock.isPending}
      onUnblock={(item) => {
        unblock.mutate({ kind: item.kind, target_id: item.target_id });
      }}
    />
  );
}
