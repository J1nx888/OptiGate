import Alert from '@mui/material/Alert';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import Skeleton from '@mui/material/Skeleton';
import Typography from '@mui/material/Typography';
import useMediaQuery from '@mui/material/useMediaQuery';
import { type ReactNode, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { type Video, type WatchEvent, watchActions } from './api';
import { EMBED_HOST, loadYouTubeApi, PLAYER_STATE, type YTPlayer } from './player';

const PROGRESS_MS = 30_000;

/** One video in YouTube's embedded player. Reports what plays, and
 *  switches back if the player ever shows a different video (design doc:
 *  "the Watch page watches its own player"). */
export function PlayerDialog({
  video,
  onClose,
  below,
  actions,
}: {
  video: Video;
  onClose: () => void;
  /** Shown under the player (the video's description). */
  below?: ReactNode;
  /** Extra buttons beside Close (the "Description" button). */
  actions?: ReactNode;
}) {
  const { t } = useTranslation('watch');
  const fullScreen = useMediaQuery('(max-width:600px)');
  // A callback ref into state, not useRef: the Dialog renders its content
  // in a portal that mounts after this component's first effect, so a
  // plain ref is still null then and the effect would never run again
  // (found by the plan's dry-run).
  const [host, setHost] = useState<HTMLDivElement | null>(null);
  const [failed, setFailed] = useState(false);
  const videoId = video.video_id;
  // Carry on where the viewer left it (internal #160); 0 = from the start.
  const start = Math.floor(video.resume_seconds ?? 0);

  useEffect(() => {
    if (!host) return undefined;
    const mount = document.createElement('div');
    host.appendChild(mount);
    let player: YTPlayer | null = null;
    let playing = false;
    let progress: number | undefined;
    let cancelled = false;

    const report = (event: WatchEvent) => {
      void watchActions.event(videoId, event, player ? player.getCurrentTime() : null);
    };
    const stopProgress = () => {
      window.clearInterval(progress);
      progress = undefined;
    };
    const onPageHide = () => {
      if (playing) report('pause');
    };

    loadYouTubeApi().then(
      (YT) => {
        if (cancelled) return;
        player = new YT.Player(mount, {
          host: EMBED_HOST,
          videoId,
          width: '100%',
          height: '100%',
          playerVars: {
            rel: 0,
            playsinline: 1,
            enablejsapi: 1,
            origin: window.location.origin,
            ...(start > 0 ? { start } : {}),
          },
          events: {
            onStateChange: (event) => {
              const shown = event.target.getVideoData().video_id;
              if (shown && shown !== videoId) {
                void watchActions.event(shown, 'unapproved', null);
                event.target.loadVideoById(videoId);
                return;
              }
              if (event.data === PLAYER_STATE.PLAYING) {
                playing = true;
                report('play');
                stopProgress();
                progress = window.setInterval(() => {
                  report('progress');
                }, PROGRESS_MS);
              } else if (event.data === PLAYER_STATE.PAUSED || event.data === PLAYER_STATE.ENDED) {
                playing = false;
                stopProgress();
                report(event.data === PLAYER_STATE.ENDED ? 'end' : 'pause');
              }
            },
            onError: () => {
              setFailed(true);
            },
          },
        });
      },
      () => {
        if (!cancelled) setFailed(true);
      },
    );
    window.addEventListener('pagehide', onPageHide);

    return () => {
      cancelled = true;
      window.removeEventListener('pagehide', onPageHide);
      stopProgress();
      if (playing) report('pause');
      player?.destroy();
      mount.remove();
    };
    // `start` is read once, when the player is made: a refreshed list must
    // not rebuild a playing player.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [host, videoId]);

  return (
    <Dialog
      open
      fullScreen={fullScreen}
      fullWidth
      maxWidth="md"
      onClose={onClose}
      aria-labelledby="watch-player-title"
    >
      <DialogTitle id="watch-player-title">{video.title}</DialogTitle>
      <DialogContent>
        {failed ? (
          <Alert severity="warning">{t('player.failed')}</Alert>
        ) : (
          <Box
            sx={{
              position: 'relative',
              width: '100%',
              aspectRatio: video.is_short === 1 ? '9 / 16' : '16 / 9',
              maxHeight: '75vh',
            }}
          >
            {/* Shown until YouTube's player draws over it. */}
            <Box role="status" sx={{ position: 'absolute', inset: 0, display: 'grid' }}>
              <Skeleton variant="rectangular" sx={{ gridArea: '1 / 1', height: '100%' }} />
              <Typography color="text.secondary" sx={{ gridArea: '1 / 1', placeSelf: 'center' }}>
                {t('player.loading')}
              </Typography>
            </Box>
            <Box
              ref={setHost}
              data-testid="watch-player"
              sx={{
                position: 'absolute',
                inset: 0,
                '& iframe': { width: '100%', height: '100%', border: 0, position: 'relative' },
              }}
            />
          </Box>
        )}
        {below}
      </DialogContent>
      <DialogActions>
        {actions}
        <Button onClick={onClose}>{t('player.close')}</Button>
      </DialogActions>
    </Dialog>
  );
}
