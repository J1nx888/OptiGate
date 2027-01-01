import Button from '@mui/material/Button';
import { useTranslation } from 'react-i18next';

import {
  type YouTubeChannel,
  type YouTubeVideo,
  youtubeApi,
  youtubeKeys,
} from '@/api/endpoints/youtube';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { ApprovedCard } from '../layout/ApprovedCard';
import { ChannelRow } from './ChannelRow';
import { VideoRow } from './VideoRow';

interface ApprovedThing {
  key: string;
  title: string;
  words: string;
  channel?: YouTubeChannel;
  video?: YouTubeVideo;
}

/** Approved channels, then single videos, in one list. */
export function Approved({
  channels,
  videos,
}: {
  channels: YouTubeChannel[];
  videos: YouTubeVideo[];
}) {
  const things: ApprovedThing[] = [
    ...channels.map((channel) => ({
      key: `channel:${channel.channel_id}`,
      title: channel.title,
      words: `${channel.title} ${channel.handle ?? ''} ${channel.channel_id}`,
      channel,
    })),
    ...videos.map((video) => ({
      key: `video:${video.video_id}`,
      title: video.title,
      words: `${video.title} ${video.channel_title ?? ''} ${video.video_id}`,
      video,
    })),
  ];
  return (
    <ApprovedCard
      things={things}
      row={({ channel, video }, tick) => (
        <>
          {channel && <ChannelRow channel={channel} tick={tick} />}
          {video && <VideoRow video={video} tick={tick} />}
        </>
      )}
      several={(ticked, clear) => (
        <RemoveSeveral ticked={ticked} total={things.length} onRemoved={clear} />
      )}
    />
  );
}

function RemoveSeveral({
  ticked,
  total,
  onRemoved,
}: {
  ticked: ApprovedThing[];
  total: number;
  onRemoved: () => void;
}) {
  const { t } = useTranslation('integrations');
  const confirm = useConfirm();
  const remove = useActionMutation({
    mutationFn: youtubeApi.removeApprovals,
    invalidate: [youtubeKeys.view],
    onSuccess: onRemoved,
  });

  const removeTicked = async () => {
    const agreed = await confirm({
      body: t('youtube.approved.confirm_remove_selected', { count: ticked.length }),
      confirmLabel: t('youtube.approved.remove'),
      destructive: true,
    });
    if (!agreed) return;
    remove.mutate({
      channel_ids: ticked.flatMap(({ channel }) => channel?.channel_id ?? []),
      video_ids: ticked.flatMap(({ video }) => video?.video_id ?? []),
    });
  };
  const removeAll = async () => {
    const agreed = await confirm({
      title: t('youtube.approved.remove_all'),
      body: t('youtube.approved.confirm_remove_all', { count: total }),
      confirmLabel: t('youtube.approved.remove_all'),
      destructive: true,
    });
    if (agreed) remove.mutate({ all: true });
  };
  return (
    <>
      <Button
        size="small"
        color="error"
        disabled={ticked.length === 0 || remove.isPending}
        onClick={() => void removeTicked()}
      >
        {t('youtube.approved.remove_selected')}
      </Button>
      <Button
        size="small"
        color="error"
        disabled={remove.isPending}
        onClick={() => void removeAll()}
      >
        {t('youtube.approved.remove_all')}
      </Button>
    </>
  );
}
