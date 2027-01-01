import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { ApiError } from '@/api/errors';
import type { Notice } from '@/api/types';

import { type SearchResponse, type SearchResult, type Video, watchActions, watchKeys } from './api';
import { sortByDate, type VideoSort } from './sort';
import { SortSelect } from './SortSelect';
import { useWatchServerText } from './useWatchServerText';
import { PlayButton, VideoCard } from './VideoCard';
import { VideoGrid } from './VideoGrid';

const SORTS: readonly VideoSort[] = ['best', 'newest', 'oldest'];

interface AskTarget {
  kind: 'video' | 'channel';
  target_id: string;
}

function askKey(target: AskTarget): string {
  return `${target.kind}:${target.target_id}`;
}

export function YouTubeResults({
  response,
  onPlay,
  onToast,
}: {
  response: SearchResponse;
  onPlay: (video: Video) => void;
  onToast: (text: string) => void;
}) {
  const { t } = useTranslation('watch');
  const serverText = useWatchServerText();
  const queryClient = useQueryClient();
  // What was asked for here: the search response is never fetched again,
  // so its `requested` flags alone left Ask enabled after asking (internal #463).
  const [asked, setAsked] = useState<ReadonlySet<string>>(() => new Set());
  const ask = useMutation<Notice, ApiError, AskTarget>({
    mutationFn: watchActions.request,
    onSuccess: async (notice, target) => {
      setAsked((before) => new Set(before).add(askKey(target)));
      onToast(serverText(notice));
      await queryClient.invalidateQueries({ queryKey: watchKeys.requests });
    },
    onError: (error) => {
      onToast(serverText(error));
    },
  });
  const [sort, setSort] = useState<VideoSort>('best');
  const videoAsked = (r: SearchResult) =>
    r.requested || asked.has(askKey({ kind: 'video', target_id: r.video_id }));
  const channelAsked = (r: SearchResult) =>
    r.channel_requested || asked.has(askKey({ kind: 'channel', target_id: r.channel_id }));
  const { search, source } = response;
  const results = sortByDate(response.results, sort);
  const asVideo = (r: SearchResult): Video => ({
    video_id: r.video_id,
    title: r.title,
    channel_id: r.channel_id,
    channel_title: r.channel_title,
    thumbnail_url: r.thumbnail_url,
    published_at: r.published_at,
    duration_seconds: null,
    is_short: null,
    resume_seconds: r.resume_seconds,
    watched: r.watched,
  });
  return (
    <>
      {source === 'saved' && (
        <Alert severity="info" sx={{ mb: 2 }}>
          {search.reason === 'daily_limit'
            ? t('search.saved_daily_limit', { days: search.retention_days })
            : t('search.saved', { days: search.retention_days })}
        </Alert>
      )}
      {results.length === 0 ? (
        <Alert severity="info">{t('search.no_results')}</Alert>
      ) : (
        <>
          <SortSelect value={sort} onChange={setSort} options={SORTS} />
          <VideoGrid>
            {results.map((r) => (
              <VideoCard
                key={r.video_id}
                video={r}
                actions={
                  r.approved && r.live_state === 'upcoming' ? undefined : r.approved ? (
                    <PlayButton
                      label={t('video.watch')}
                      onClick={() => {
                        onPlay(asVideo(r));
                      }}
                    />
                  ) : (
                    <>
                      <Button
                        size="small"
                        variant="outlined"
                        disabled={videoAsked(r) || ask.isPending}
                        onClick={() => {
                          ask.mutate({ kind: 'video', target_id: r.video_id });
                        }}
                      >
                        {videoAsked(r) ? t('video.asked') : t('video.ask')}
                      </Button>
                      <Button
                        size="small"
                        disabled={channelAsked(r) || ask.isPending}
                        onClick={() => {
                          ask.mutate({ kind: 'channel', target_id: r.channel_id });
                        }}
                      >
                        {channelAsked(r) ? t('video.asked') : t('video.ask_channel')}
                      </Button>
                    </>
                  )
                }
              />
            ))}
          </VideoGrid>
        </>
      )}
    </>
  );
}
