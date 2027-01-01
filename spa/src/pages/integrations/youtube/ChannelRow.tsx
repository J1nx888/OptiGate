import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import {
  type ChannelContent,
  type YouTubeChannel,
  youtubeApi,
  youtubeKeys,
} from '@/api/endpoints/youtube';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { sentences } from '@/pages/devices/sentences';
import { ListRow } from '@/components/rows/ListRow';
import { ChangeRow } from '@/components/rows/ChangeRow';

import { AccessForm } from '../layout/AccessForm';
import { useForWhom } from '../layout/useForWhom';
import { useWhoNames } from '../layout/useWhoNames';
import { ApprovedRow } from './ApprovedRow';
import { ContentSelect } from './ContentSelect';

function contentOf(channel: YouTubeChannel): ChannelContent {
  if (!channel.include_videos) return 'shorts';
  return channel.include_shorts ? 'both' : 'videos';
}

export function ChannelRow({ channel, tick }: { channel: YouTubeChannel; tick: ReactNode }) {
  const { t } = useTranslation('integrations');
  const who = useWhoNames();
  const forWhom = useForWhom();
  const { channel_id: id, title } = channel;
  const liveNames = channel.include_live && who(channel.live_access);
  const live = liveNames
    ? t('youtube.rows.live_on', { names: liveNames })
    : !channel.include_live && t('youtube.rows.live_off');
  return (
    <ApprovedRow
      kind="channel"
      id={id}
      title={title}
      access={channel.access}
      tick={tick}
      state={sentences([
        t('youtube.requests.kind.channel'),
        forWhom(channel.access),
        t(`youtube.rows.content_${contentOf(channel)}`),
        live,
        channel.sync_error && t('youtube.rows.update_failed'),
      ])}
    >
      <ContentRow id={id} title={title} content={contentOf(channel)} />
      <LiveRow channel={channel} state={live || null} />
      <ListRow
        actions={null}
        hint={
          <>
            {sentences([
              t('youtube.rows.videos', { count: channel.video_count }),
              channel.older_videos === 'loading' && t('youtube.approved.older_loading'),
              channel.older_videos === 'limit' && t('youtube.approved.older_limit'),
            ])}{' '}
            {channel.sync_error ?? (
              <>
                {t('youtube.approved.synced')} <Timestamp value={channel.last_synced_at} />
              </>
            )}
          </>
        }
      >
        {t('youtube.approved.videos')}
      </ListRow>
    </ApprovedRow>
  );
}

/** Its videos, those and its Shorts, or its Shorts only. */
function ContentRow({
  id,
  title,
  content,
}: {
  id: string;
  title: string;
  content: ChannelContent;
}) {
  const { t } = useTranslation('integrations');
  const save = useActionMutation({
    mutationFn: youtubeApi.setChannelContent,
    invalidate: [youtubeKeys.view],
  });
  return (
    <ListRow
      actions={
        <ContentSelect
          value={content}
          label={t('youtube.approved.content_for', { title })}
          disabled={save.isPending}
          onChange={(next) => {
            save.mutate({ id, content: next });
          }}
        />
      }
    >
      {t('youtube.approved.content')}
    </ListRow>
  );
}

/** Who its live streams are on for (internal #310). */
function LiveRow({ channel, state }: { channel: YouTubeChannel; state: string | null }) {
  const { t } = useTranslation('integrations');
  const save = useActionMutation({
    mutationFn: youtubeApi.setChannelLive,
    invalidate: [youtubeKeys.view],
  });
  return (
    <ChangeRow
      title={t('youtube.approved.live')}
      what={t('youtube.approved.live_for', { title: channel.title })}
      state={state}
    >
      <AccessForm
        access={channel.live_access}
        hint={t('youtube.approved.live_hint')}
        busy={save.isPending}
        onSave={(access) => {
          save.mutate({ id: channel.channel_id, access });
        }}
      />
    </ChangeRow>
  );
}
