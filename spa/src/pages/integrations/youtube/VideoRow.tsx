import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import type { YouTubeVideo } from '@/api/endpoints/youtube';
import { sentences } from '@/pages/devices/sentences';

import { useForWhom } from '../layout/useForWhom';
import { ApprovedRow } from './ApprovedRow';

export function VideoRow({ video, tick }: { video: YouTubeVideo; tick: ReactNode }) {
  const { t } = useTranslation('integrations');
  const forWhom = useForWhom();
  return (
    <ApprovedRow
      kind="video"
      id={video.video_id}
      title={video.title}
      access={video.access}
      tick={tick}
      state={sentences([
        video.channel_title
          ? t('youtube.rows.one_video_from', { channel: video.channel_title })
          : t('youtube.rows.one_video'),
        forWhom(video.access),
      ])}
    />
  );
}
