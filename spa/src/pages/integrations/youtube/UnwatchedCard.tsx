import { useTranslation } from 'react-i18next';

import { type YouTubeUnwatched, youtubeApi, youtubeKeys } from '@/api/endpoints/youtube';

import { UnwatchedCard as SharedUnwatchedCard } from '../UnwatchedCard';

/** YouTube approvals no switched-on person has on their Watch page any more. */
export function UnwatchedCard({ items }: { items: YouTubeUnwatched[] }) {
  const { t } = useTranslation('integrations');

  return (
    <SharedUnwatchedCard
      items={items}
      tableId="youtube-unwatched"
      hint={t('youtube.unwatched.hint')}
      integration="youtube"
      detail={(item) => (
        <>
          {t(`youtube.requests.kind.${item.kind}`)}
          {item.channel_title ? ` · ${item.channel_title}` : ''}
        </>
      )}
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
