import Button from '@mui/material/Button';
import Card from '@mui/material/Card';
import CardActionArea from '@mui/material/CardActionArea';
import CardActions from '@mui/material/CardActions';
import CardContent from '@mui/material/CardContent';
import CardMedia from '@mui/material/CardMedia';
import Chip from '@mui/material/Chip';
import IconButton from '@mui/material/IconButton';
import LinearProgress from '@mui/material/LinearProgress';
import Typography from '@mui/material/Typography';
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';

import type { LiveState } from './api';
import { formatDuration, formatPosted, formatStarts } from './format';
import { StarIcon, StarOutlineIcon } from './icons';

export interface CardVideo {
  video_id: string;
  title: string;
  channel_title: string | null;
  thumbnail_url: string | null;
  duration_seconds?: number | null;
  published_at?: string | null;
  resume_seconds?: number;
  watched?: boolean;
  favorite?: boolean;
  live_state?: LiveState | null;
  live_starts_at?: string | null;
}

/** A video tile: tapping it plays it (onPlay), or `actions` replace that
 *  for search results that can't be played yet. */
export function VideoCard({
  video,
  onPlay,
  onFavorite,
  actions,
}: {
  video: CardVideo;
  onPlay?: () => void;
  /** Shows a star on the tile that adds or removes a favorite. */
  onFavorite?: () => void;
  actions?: ReactNode;
}) {
  const { t, i18n } = useTranslation('watch');
  // A stream on air or waiting to start has no length and no place to carry on from.
  const onAir = video.live_state === 'live' || video.live_state === 'upcoming';
  const duration = onAir ? null : formatDuration(video.duration_seconds ?? null);
  const posted = formatPosted(video.published_at, i18n.language);
  const starts = formatStarts(video.live_starts_at, i18n.language);
  // How far the viewer got: a bar under the picture (full once finished).
  const resume = video.resume_seconds ?? 0;
  const length = video.duration_seconds ?? 0;
  const percent = onAir
    ? 0
    : video.watched
      ? 100
      : resume > 0 && length > 0
        ? Math.min(100, Math.round((resume / length) * 100))
        : resume > 0
          ? 50
          : 0;
  const progressLabel = video.watched
    ? t('video.watched')
    : t('video.resume_at', { time: formatDuration(resume) ?? '' });
  const body = (
    <>
      {onAir && (
        <Chip
          size="small"
          label={video.live_state === 'live' ? t('video.live') : t('video.upcoming')}
          color={video.live_state === 'live' ? 'error' : 'default'}
          sx={{ position: 'absolute', top: 8, left: 8, zIndex: 1, fontWeight: 700 }}
        />
      )}
      {video.thumbnail_url && (
        <CardMedia
          component="img"
          image={video.thumbnail_url}
          alt=""
          sx={{ aspectRatio: '16 / 9' }}
        />
      )}
      {percent > 0 && (
        <LinearProgress
          variant="determinate"
          value={percent}
          aria-label={progressLabel}
          sx={{ height: 4 }}
        />
      )}
      <CardContent sx={{ pb: 1 }}>
        <Typography variant="subtitle2" component="h3" sx={{ lineHeight: 1.3 }}>
          {video.title}
        </Typography>
        <Typography variant="caption" color="text.secondary" component="div">
          {[video.channel_title, duration].filter(Boolean).join(' · ')}
        </Typography>
        {percent > 0 && (
          <Typography variant="caption" color="text.secondary" component="div">
            {progressLabel}
          </Typography>
        )}
        {video.live_state === 'upcoming' && starts ? (
          <Typography variant="caption" color="text.secondary" component="div">
            {t('video.starts', { time: starts })}
          </Typography>
        ) : (
          posted && (
            <Typography variant="caption" color="text.secondary" component="div">
              {t('video.posted', { date: posted })}
            </Typography>
          )
        )}
      </CardContent>
    </>
  );
  return (
    <Card
      variant="outlined"
      sx={{ height: '100%', display: 'flex', flexDirection: 'column', position: 'relative' }}
    >
      {onPlay ? <CardActionArea onClick={onPlay}>{body}</CardActionArea> : body}
      {onFavorite && (
        <IconButton
          size="small"
          aria-pressed={video.favorite === true}
          aria-label={t(video.favorite ? 'video.favorite_remove' : 'video.favorite_add', {
            title: video.title,
          })}
          onClick={onFavorite}
          sx={{
            position: 'absolute',
            top: 4,
            right: 4,
            bgcolor: 'background.paper',
            color: video.favorite ? 'warning.main' : 'text.secondary',
            '&:hover': { bgcolor: 'background.paper' },
          }}
        >
          {video.favorite ? <StarIcon fontSize="small" /> : <StarOutlineIcon fontSize="small" />}
        </IconButton>
      )}
      {actions && (
        <CardActions sx={{ mt: 'auto', flexWrap: 'wrap', gap: 0.5 }}>{actions}</CardActions>
      )}
    </Card>
  );
}

export function PlayButton({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <Button size="small" variant="contained" onClick={onClick}>
      {label}
    </Button>
  );
}
