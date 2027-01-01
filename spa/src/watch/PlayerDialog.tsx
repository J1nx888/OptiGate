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

import { restrictedModeSeen, type Video, watchActions } from './api';
import { runPlayer } from './player';
import { youtubePlayer } from './youtubePlayer';

/** One video in YouTube's embedded player, run by runPlayer(): it reports
 *  what plays, and switches back if the player ever shows a different
 *  video. */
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
  // Why the player failed: null while it hasn't; 'restricted_mode' once the
  // server says YouTube's Restricted Mode is on for this device (internal #336).
  const [failure, setFailure] = useState<null | 'unknown' | 'restricted_mode'>(null);
  const videoId = video.video_id;
  // Carry on where the viewer left it (internal #160); 0 = from the start.
  const start = Math.floor(video.resume_seconds ?? 0);

  useEffect(() => {
    if (!host) return undefined;
    const mount = document.createElement('div');
    host.appendChild(mount);
    const stop = runPlayer(
      youtubePlayer,
      mount,
      { id: videoId, start },
      (id, event, position) => void watchActions.event(id, event, position),
      () => {
        setFailure('unknown');
      },
    );

    return () => {
      stop();
      mount.remove();
    };
    // `start` is read once, when the player is made: a refreshed list must
    // not rebuild a playing player.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [host, videoId]);

  // Its own effect: the message replaces the player's box, which ends the
  // player's effect above.
  useEffect(() => {
    if (failure !== 'unknown') return undefined;
    let open = true;
    void restrictedModeSeen(videoId).then((restricted) => {
      if (open && restricted) setFailure('restricted_mode');
    });

    return () => {
      open = false;
    };
  }, [failure, videoId]);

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
        {failure ? (
          <Alert severity="warning">
            {t(failure === 'restricted_mode' ? 'player.restricted_mode' : 'player.failed')}
          </Alert>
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
