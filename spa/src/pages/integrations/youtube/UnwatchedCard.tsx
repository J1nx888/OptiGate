import { useTranslation } from 'react-i18next';

import { type YouTubeUnwatched, youtubeApi, youtubeKeys } from '@/api/endpoints/youtube';

import { UnwatchedCard as SharedUnwatchedCard } from '../UnwatchedCard';
import { useThingDetail } from './useThingDetail';

/** YouTube approvals no switched-on child has on their Watch page any more. */
export function UnwatchedCard({ items }: { items: YouTubeUnwatched[] }) {
  const { t } = useTranslation('integrations');
  const detail = useThingDetail();

  return (
    <SharedUnwatchedCard
      items={items}
      hint={t('youtube.unwatched.hint')}
      integration="youtube"
      detail={detail}
      keep={(item) => youtubeApi.keepUnwatched({ kind: item.kind, target_id: item.target_id })}
      remove={(item) =>
        youtubeApi.removeApprovals(
          item.kind === 'video'
            ? { video_ids: [item.target_id] }
            : { channel_ids: [item.target_id] },
        )
      }
      invalidate={[youtubeKeys.view]}
    />
  );
}
