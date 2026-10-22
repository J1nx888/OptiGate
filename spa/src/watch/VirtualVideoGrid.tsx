import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import { useTheme } from '@mui/material/styles';
import Typography from '@mui/material/Typography';
import useMediaQuery from '@mui/material/useMediaQuery';
import { visuallyHidden } from '@mui/utils';
import { useWindowVirtualizer } from '@tanstack/react-virtual';
import { type ReactNode, useEffect } from 'react';
import { useTranslation } from 'react-i18next';

import { usePageOffsetTop } from '@/hooks/usePageOffsetTop';

import { VideoGridSkeleton } from './Loading';

const ROW_HEIGHT_ESTIMATE = 260;
const ROW_GAP = 12;
const OVERSCAN_ROWS = 3;
// The next page is asked for this many rows before the end comes on screen.
const LOAD_AHEAD_ROWS = 2;
// Lists shorter than this don't say where they end.
const SAY_END_FROM = 24;

/** Cards per row: the same steps as VideoGrid. */
function useColumns(): number {
  const theme = useTheme();
  const wide = useMediaQuery(theme.breakpoints.up('md'));
  const medium = useMediaQuery(theme.breakpoints.up('sm'));

  if (wide) return 4;
  return medium ? 3 : 2;
}

/** A grid of videos that can be thousands long (internal #154). Only the rows
 *  near the screen are drawn, and the page itself scrolls. More videos
 *  load as the end comes near; the button does the same for anyone who
 *  doesn't scroll. */
export function VirtualVideoGrid<T extends { video_id: string }>({
  videos,
  renderCard,
  hasMore,
  loadingMore,
  onMore,
}: {
  videos: readonly T[];
  renderCard: (video: T) => ReactNode;
  hasMore: boolean;
  loadingMore: boolean;
  onMore: () => void;
}) {
  const { t } = useTranslation('watch');
  const columns = useColumns();
  const rowCount = Math.ceil(videos.length / columns);

  const [measureTop, top] = usePageOffsetTop();

  const virtualizer = useWindowVirtualizer({
    count: rowCount,
    estimateSize: () => ROW_HEIGHT_ESTIMATE,
    overscan: OVERSCAN_ROWS,
    gap: ROW_GAP,
    scrollMargin: top,
  });
  const rows = virtualizer.getVirtualItems();
  const lastDrawnRow = rows.at(-1)?.index ?? -1;
  const nearEnd = lastDrawnRow >= rowCount - 1 - LOAD_AHEAD_ROWS;

  useEffect(() => {
    if (hasMore && !loadingMore && nearEnd) onMore();
  }, [hasMore, loadingMore, nearEnd, onMore]);

  return (
    <Box component="section" sx={{ mb: 3 }}>
      <Typography role="status" sx={visuallyHidden}>
        {t('list.showing', { count: videos.length })}
      </Typography>
      <Box
        ref={measureTop}
        data-testid="watch-video-grid"
        style={{ height: virtualizer.getTotalSize() }}
        sx={{ position: 'relative' }}
      >
        {rows.map((row) => (
          <Box
            key={row.key}
            ref={virtualizer.measureElement}
            data-index={row.index}
            style={{ transform: `translateY(${String(row.start - top)}px)` }}
            sx={{ position: 'absolute', top: 0, left: 0, width: '100%', display: 'grid', gap: 1.5 }}
          >
            <Box
              sx={{ display: 'grid', gap: 1.5 }}
              style={{ gridTemplateColumns: `repeat(${String(columns)}, minmax(0, 1fr))` }}
            >
              {videos.slice(row.index * columns, (row.index + 1) * columns).map(renderCard)}
            </Box>
          </Box>
        ))}
      </Box>
      {loadingMore && <VideoGridSkeleton count={columns} label={t('list.loading_more')} />}
      {hasMore && !loadingMore && (
        <Button onClick={onMore} sx={{ mt: 1.5 }}>
          {t('list.more')}
        </Button>
      )}
      {!hasMore && videos.length >= SAY_END_FROM && (
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1.5 }}>
          {t('list.end')}
        </Typography>
      )}
    </Box>
  );
}
