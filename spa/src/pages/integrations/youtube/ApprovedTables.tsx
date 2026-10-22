import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import Stack from '@mui/material/Stack';
import Switch from '@mui/material/Switch';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  type ChannelContent,
  type YouTubeChannel,
  type YouTubeVideo,
  youtubeApi,
  youtubeKeys,
} from '@/api/endpoints/youtube';
import type { AccessSelection } from '@/api/types';
import { AccessSelector } from '@/components/AccessSelector';
import { type Column, DataTable } from '@/components/DataTable';
import { ItemLink } from '@/components/ItemLink';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { ContentSelect } from './ContentSelect';

type Kind = 'channels' | 'videos';
function contentOf(channel: YouTubeChannel): ChannelContent {
  if (!channel.include_videos) return 'shorts';
  return channel.include_shorts ? 'both' : 'videos';
}
interface Editing {
  kind: Kind;
  id: string;
  title: string;
  access: AccessSelection;
}

export function ApprovedTables({
  channels,
  videos,
}: {
  channels: YouTubeChannel[];
  videos: YouTubeVideo[];
}) {
  const { t } = useTranslation('integrations');
  const confirm = useConfirm();
  const [editing, setEditing] = useState<Editing | null>(null);
  // The lists get long: each table filters as the parent types.
  const [channelFilter, setChannelFilter] = useState('');
  const [videoFilter, setVideoFilter] = useState('');
  const filterBox = (label: string, value: string, onChange: (text: string) => void) => (
    <div>
      <TextField
        type="search"
        size="small"
        label={label}
        value={value}
        onChange={(e) => {
          onChange(e.target.value);
        }}
        sx={{ width: '100%', maxWidth: 360 }}
      />
    </div>
  );
  const setAccess = useActionMutation({
    mutationFn: youtubeApi.setAccess,
    invalidate: [youtubeKeys.view],
    onSuccess: () => {
      setEditing(null);
    },
  });
  const remove = useActionMutation({
    mutationFn: youtubeApi.remove,
    invalidate: [youtubeKeys.view],
  });
  const block = useActionMutation({
    mutationFn: youtubeApi.block,
    invalidate: [youtubeKeys.view],
  });
  const setContent = useActionMutation({
    mutationFn: youtubeApi.setChannelContent,
    invalidate: [youtubeKeys.view],
  });
  const setLive = useActionMutation({
    mutationFn: youtubeApi.setChannelLive,
    invalidate: [youtubeKeys.view],
  });
  const [pickedChannels, setPickedChannels] = useState<ReadonlySet<number | string>>(new Set());
  const [pickedVideos, setPickedVideos] = useState<ReadonlySet<number | string>>(new Set());
  const removeMany = useActionMutation({
    mutationFn: youtubeApi.removeApprovals,
    invalidate: [youtubeKeys.view],
    onSuccess: () => {
      setPickedChannels(new Set());
      setPickedVideos(new Set());
    },
  });
  const total = channels.length + videos.length;
  const bulk = (kind: Kind, picked: ReadonlySet<number | string>) => (
    <Button
      size="small"
      color="error"
      disabled={picked.size === 0 || removeMany.isPending}
      onClick={async () => {
        if (
          await confirm({
            body: t('youtube.approved.confirm_remove_selected', { count: picked.size }),
            confirmLabel: t('youtube.approved.remove'),
            destructive: true,
          })
        ) {
          const ids = [...picked].map(String);
          removeMany.mutate(kind === 'channels' ? { channel_ids: ids } : { video_ids: ids });
        }
      }}
    >
      {t('youtube.approved.remove_selected', { count: picked.size })}
    </Button>
  );
  const who = (access: AccessSelection) =>
    access.is_global
      ? t('youtube.approved.everyone')
      : t('youtube.approved.count', {
          count: access.user_ids.length + access.group_ids.length + access.device_ids.length,
        });
  const actions = (kind: Kind, id: string, title: string, access: AccessSelection) => (
    <Stack direction="row" spacing={1}>
      <Button
        size="small"
        onClick={() => {
          setEditing({ kind, id, title, access });
        }}
      >
        {t('youtube.approved.edit')}
      </Button>
      <Button
        size="small"
        color="error"
        onClick={async () => {
          if (
            await confirm({
              body: t('youtube.approved.confirm_remove', { title }),
              confirmLabel: t('youtube.approved.remove'),
            })
          ) {
            remove.mutate({ kind, id });
          }
        }}
      >
        {t('youtube.approved.remove')}
      </Button>
      <Button
        size="small"
        color="error"
        disabled={block.isPending}
        onClick={async () => {
          if (
            await confirm({
              body: t('youtube.approved.confirm_block', { title }),
              confirmLabel: t('youtube.approved.block'),
              destructive: true,
            })
          ) {
            block.mutate({ kind: kind === 'channels' ? 'channel' : 'video', target: id });
          }
        }}
      >
        {t('youtube.approved.block')}
      </Button>
    </Stack>
  );
  const channelColumns: Column<YouTubeChannel>[] = [
    {
      id: 'title',
      header: t('youtube.approved.channel'),
      cell: (c) => (
        <ItemLink integration="youtube" kind="channel" id={c.channel_id}>
          {c.title}
        </ItemLink>
      ),
      sortKind: 'text',
      sortValue: (c) => c.title,
      filterValue: (c) => `${c.title} ${c.handle ?? ''} ${c.channel_id}`,
    },
    {
      id: 'videos',
      header: t('youtube.approved.videos'),
      cell: (c) => (
        <>
          {c.video_count}
          {c.older_videos !== 'complete' && (
            <Hint component="div">
              {c.older_videos === 'limit'
                ? t('youtube.approved.older_limit')
                : t('youtube.approved.older_loading')}
            </Hint>
          )}
        </>
      ),
      sortKind: 'num',
      sortValue: (c) => c.video_count,
    },
    { id: 'who', header: t('youtube.approved.who'), cell: (c) => who(c.access) },
    {
      id: 'content',
      header: t('youtube.approved.content'),
      cell: (c) => (
        <ContentSelect
          value={contentOf(c)}
          label={t('youtube.approved.content_for', { title: c.title })}
          disabled={setContent.isPending}
          onChange={(content) => {
            setContent.mutate({ id: c.channel_id, content });
          }}
        />
      ),
    },
    {
      id: 'live',
      header: t('youtube.approved.live'),
      cell: (c) => (
        <Switch
          checked={c.include_live}
          disabled={setLive.isPending}
          slotProps={{
            input: { 'aria-label': t('youtube.approved.live_for', { title: c.title }) },
          }}
          onChange={(_event, include_live) => {
            setLive.mutate({ id: c.channel_id, include_live });
          }}
        />
      ),
    },
    {
      id: 'synced',
      header: t('youtube.approved.synced'),
      cell: (c) =>
        c.sync_error ? (
          <Hint component="span">{c.sync_error}</Hint>
        ) : (
          <Timestamp value={c.last_synced_at} />
        ),
    },
    {
      id: 'actions',
      header: '',
      cell: (c) => actions('channels', c.channel_id, c.title, c.access),
    },
  ];
  const videoColumns: Column<YouTubeVideo>[] = [
    {
      id: 'title',
      header: t('youtube.approved.video'),
      cell: (v) => (
        <ItemLink integration="youtube" kind="video" id={v.video_id}>
          {v.title}
        </ItemLink>
      ),
      sortKind: 'text',
      sortValue: (v) => v.title,
      filterValue: (v) => `${v.title} ${v.channel_title ?? ''} ${v.video_id}`,
    },
    { id: 'channel', header: t('youtube.approved.channel'), cell: (v) => v.channel_title ?? '' },
    { id: 'who', header: t('youtube.approved.who'), cell: (v) => who(v.access) },
    { id: 'actions', header: '', cell: (v) => actions('videos', v.video_id, v.title, v.access) },
  ];
  return (
    <>
      <SectionCard
        title={t('youtube.approved.channels_title', { count: channels.length })}
        actions={bulk('channels', pickedChannels)}
      >
        {channels.length > 0 &&
          filterBox(t('youtube.approved.search_channels'), channelFilter, setChannelFilter)}
        <DataTable
          filterText={channelFilter}
          virtual
          selectable
          selected={pickedChannels}
          onSelectedChange={setPickedChannels}
          tableId="youtube-channels"
          ariaLabel={t('youtube.approved.channels_aria')}
          columns={channelColumns}
          rows={channels}
          getRowId={(c) => c.channel_id}
          emptyText={
            channelFilter.trim()
              ? t('youtube.approved.no_match')
              : t('youtube.approved.no_channels')
          }
        />
      </SectionCard>
      <SectionCard
        title={t('youtube.approved.videos_title', { count: videos.length })}
        actions={bulk('videos', pickedVideos)}
      >
        {videos.length > 0 &&
          filterBox(t('youtube.approved.search_videos'), videoFilter, setVideoFilter)}
        <DataTable
          filterText={videoFilter}
          virtual
          selectable
          selected={pickedVideos}
          onSelectedChange={setPickedVideos}
          tableId="youtube-videos"
          ariaLabel={t('youtube.approved.videos_aria')}
          columns={videoColumns}
          rows={videos}
          getRowId={(v) => v.video_id}
          emptyText={
            videoFilter.trim() ? t('youtube.approved.no_match') : t('youtube.approved.no_videos')
          }
        />
        {total > 0 && (
          <div>
            <Button
              color="error"
              disabled={removeMany.isPending}
              onClick={async () => {
                if (
                  await confirm({
                    title: t('youtube.approved.remove_all'),
                    body: t('youtube.approved.confirm_remove_all', { count: total }),
                    confirmLabel: t('youtube.approved.remove_all'),
                    destructive: true,
                  })
                ) {
                  removeMany.mutate({ all: true });
                }
              }}
            >
              {t('youtube.approved.remove_all')}
            </Button>
          </div>
        )}
      </SectionCard>
      {editing && (
        <Dialog
          open
          onClose={() => {
            setEditing(null);
          }}
          aria-labelledby="youtube-access-title"
          fullWidth
          maxWidth="md"
        >
          <DialogTitle id="youtube-access-title">
            {t('youtube.approved.who_title', { title: editing.title })}
          </DialogTitle>
          <DialogContent>
            <AccessSelector
              variant="allow"
              value={editing.access}
              onChange={(access) => {
                setEditing({ ...editing, access });
              }}
            />
          </DialogContent>
          <DialogActions>
            <Button
              onClick={() => {
                setEditing(null);
              }}
            >
              {t('youtube.approved.cancel')}
            </Button>
            <Button
              variant="contained"
              disabled={setAccess.isPending}
              onClick={() => {
                setAccess.mutate({ kind: editing.kind, id: editing.id, access: editing.access });
              }}
            >
              {t('youtube.approved.save')}
            </Button>
          </DialogActions>
        </Dialog>
      )}
    </>
  );
}
