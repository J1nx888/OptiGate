import Box from '@mui/material/Box';
import Card from '@mui/material/Card';
import Skeleton from '@mui/material/Skeleton';
import Typography from '@mui/material/Typography';
import { useTranslation } from 'react-i18next';

const TILES = [0, 1, 2, 3, 4, 5, 6, 7];

/** Grey video tiles shown while a list of videos is on its way, so a kid
 *  can see that something is happening (owner request 2026-10-03). The
 *  text is what a screen reader announces; the tiles are decoration. */
export function VideoGridSkeleton({ count = 8, label }: { count?: number; label?: string }) {
  const { t } = useTranslation('watch');
  return (
    <Box role="status" sx={{ mb: 3 }}>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
        {label ?? t('loading')}
      </Typography>
      <Box
        aria-hidden
        sx={{
          display: 'grid',
          gap: 1.5,
          gridTemplateColumns: {
            xs: 'repeat(2, minmax(0, 1fr))',
            sm: 'repeat(3, minmax(0, 1fr))',
            md: 'repeat(4, minmax(0, 1fr))',
          },
        }}
      >
        {TILES.slice(0, count).map((n) => (
          <Card key={n} variant="outlined">
            <Skeleton variant="rectangular" sx={{ aspectRatio: '16 / 9', height: 'auto' }} />
            <Box sx={{ p: 1.5 }}>
              <Skeleton width="90%" />
              <Skeleton width="55%" />
            </Box>
          </Card>
        ))}
      </Box>
    </Box>
  );
}

/** Grey rows for a list (My requests) that is on its way. */
export function ListSkeleton({ rows = 3 }: { rows?: number }) {
  const { t } = useTranslation('watch');
  return (
    <Box role="status">
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>
        {t('loading')}
      </Typography>
      <Box aria-hidden>
        {TILES.slice(0, rows).map((n) => (
          <Skeleton key={n} height={48} />
        ))}
      </Box>
    </Box>
  );
}
