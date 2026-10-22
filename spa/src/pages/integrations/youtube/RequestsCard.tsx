import Button from '@mui/material/Button';
import Stack from '@mui/material/Stack';
import TextField from '@mui/material/TextField';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import {
  type ChannelContent,
  type YouTubeRequest,
  youtubeApi,
  youtubeKeys,
} from '@/api/endpoints/youtube';
import { type Column, DataTable } from '@/components/DataTable';
import { ItemLink } from '@/components/ItemLink';
import { Hint, SectionCard } from '@/components/SectionCard';
import { Timestamp } from '@/components/Timestamp';
import { useActionMutation } from '@/hooks/useActionMutation';
import { useConfirm } from '@/hooks/useConfirm';

import { ContentSelect } from './ContentSelect';
import { PreviousDeclines } from './PreviousDeclines';

export function RequestsCard({ requests }: { requests: YouTubeRequest[] }) {
  const { t } = useTranslation('integrations');
  const [notes, setNotes] = useState<Record<number, string>>({});
  // What "Approve channel" will cover, per request. Left alone, nothing is
  // sent, so a channel that is already approved keeps its own setting.
  const [contents, setContents] = useState<Record<number, ChannelContent>>({});
  const decide = useActionMutation({
    mutationFn: youtubeApi.decide,
    invalidate: [youtubeKeys.view],
  });
  const confirm = useConfirm();
  // Blocking declines the request (and any other waiting for the same thing).
  const block = useActionMutation({
    mutationFn: youtubeApi.block,
    invalidate: [youtubeKeys.view],
  });
  const askBlock = async (kind: 'video' | 'channel', target: string, title: string) => {
    if (
      await confirm({
        body: t('youtube.requests.confirm_block', { title }),
        confirmLabel: t('youtube.requests.block'),
        destructive: true,
      })
    ) {
      block.mutate({ kind, target });
    }
  };
  const busy = decide.isPending || block.isPending;
  const pending = requests.filter((r) => r.status === 'pending');
  const columns: Column<YouTubeRequest>[] = [
    {
      id: 'what',
      header: t('youtube.requests.what'),
      cell: (r) => (
        <>
          <ItemLink integration="youtube" kind={r.kind} id={r.target_id}>
            {r.title}
          </ItemLink>
          <Hint component="div">
            {t(`youtube.requests.kind.${r.kind}`)}
            {r.kind === 'video' && r.channel_title && (
              <>
                {' · '}
                <ItemLink integration="youtube" kind="channel" id={r.channel_id}>
                  {r.channel_title}
                </ItemLink>
              </>
            )}
          </Hint>
          <PreviousDeclines previous={r.previous} />
        </>
      ),
    },
    { id: 'who', header: t('youtube.requests.who'), cell: (r) => r.requester.name },
    {
      id: 'when',
      header: t('youtube.requests.when'),
      cell: (r) => <Timestamp value={r.created_at} />,
    },
    {
      id: 'actions',
      header: '',
      cell: (r) => (
        <Stack spacing={1}>
          <TextField
            size="small"
            label={t('youtube.requests.note')}
            value={notes[r.id] ?? ''}
            onChange={(e) => {
              setNotes({ ...notes, [r.id]: e.target.value });
            }}
          />
          {r.channel_id && (
            <div>
              <ContentSelect
                value={contents[r.id] ?? 'videos'}
                label={t('youtube.requests.channel_content')}
                showLabel
                onChange={(content) => {
                  setContents({ ...contents, [r.id]: content });
                }}
              />
            </div>
          )}

          <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
            {r.kind === 'video' && (
              <Button
                size="small"
                variant="contained"
                disabled={decide.isPending}
                onClick={() => {
                  decide.mutate({ requestId: r.id, action: 'approve_video', note: notes[r.id] });
                }}
              >
                {t('youtube.requests.approve_video')}
              </Button>
            )}
            {r.channel_id && (
              <Button
                size="small"
                disabled={decide.isPending}
                onClick={() => {
                  decide.mutate({
                    requestId: r.id,
                    action: 'approve_channel',
                    note: notes[r.id],
                    content: contents[r.id],
                  });
                }}
              >
                {t('youtube.requests.approve_channel')}
              </Button>
            )}
            <Button
              size="small"
              color="error"
              disabled={decide.isPending}
              onClick={() => {
                decide.mutate({ requestId: r.id, action: 'decline', note: notes[r.id] });
              }}
            >
              {t('youtube.requests.decline')}
            </Button>
            <Button
              size="small"
              color="error"
              disabled={busy}
              onClick={() => {
                void askBlock(r.kind, r.target_id, r.title);
              }}
            >
              {r.kind === 'channel'
                ? t('youtube.requests.block_channel')
                : t('youtube.requests.block')}
            </Button>
            {r.kind === 'video' && r.channel_id && (
              <Button
                size="small"
                color="error"
                disabled={busy}
                onClick={() => {
                  void askBlock('channel', r.channel_id ?? '', r.channel_title ?? r.title);
                }}
              >
                {t('youtube.requests.block_channel')}
              </Button>
            )}
          </Stack>
        </Stack>
      ),
    },
  ];
  return (
    <SectionCard
      title={t('youtube.requests.title', { count: pending.length })}
      highlight={pending.length > 0}
    >
      <Hint>{t('youtube.requests.hint')}</Hint>
      <DataTable
        tableId="youtube-requests"
        ariaLabel={t('youtube.requests.aria')}
        columns={columns}
        rows={pending}
        getRowId={(r) => r.id}
        emptyText={t('youtube.requests.empty')}
      />
    </SectionCard>
  );
}
