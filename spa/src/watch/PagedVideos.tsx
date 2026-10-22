import Alert from '@mui/material/Alert';
import type { InfiniteData, UseInfiniteQueryResult } from '@tanstack/react-query';
import { type ReactNode, useCallback, useMemo } from 'react';
import { useTranslation } from 'react-i18next';

import type { Video, VideoPage } from './api';
import { VideoGridSkeleton } from './Loading';
import { VirtualVideoGrid } from './VirtualVideoGrid';

/** Every video of the pages loaded so far, each one once: a page can
 *  repeat a video when the list changed between two requests. */
function loadedVideos(data: InfiniteData<VideoPage> | undefined): Video[] {
  const byId = new Map<string, Video>();

  for (const page of data?.pages ?? []) {
    for (const video of page.videos) {
      if (!byId.has(video.video_id)) byId.set(video.video_id, video);
    }
  }

  return [...byId.values()];
}

/** A list of videos that loads a page at a time (internal #154): placeholders
 *  while the first page is on its way, `empty` when there is nothing. */
export function PagedVideos({
  query,
  renderCard,
  loadingLabel,
  empty,
}: {
  query: UseInfiniteQueryResult<InfiniteData<VideoPage>>;
  renderCard: (video: Video) => ReactNode;
  loadingLabel?: string;
  empty: ReactNode;
}) {
  const { t } = useTranslation('watch');
  const videos = useMemo(() => loadedVideos(query.data), [query.data]);
  const { fetchNextPage } = query;
  const more = useCallback(() => {
    void fetchNextPage();
  }, [fetchNextPage]);

  if (query.isPending) return <VideoGridSkeleton label={loadingLabel} />;
  if (query.isError) return <Alert severity="error">{t('errors.generic')}</Alert>;
  if (videos.length === 0) return empty;

  return (
    <VirtualVideoGrid
      videos={videos}
      renderCard={renderCard}
      hasMore={query.hasNextPage}
      loadingMore={query.isFetchingNextPage}
      onMore={more}
    />
  );
}
