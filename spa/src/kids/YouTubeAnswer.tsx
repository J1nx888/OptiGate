import Alert from '@mui/material/Alert';
import AlertTitle from '@mui/material/AlertTitle';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Chip from '@mui/material/Chip';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useMutation } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';

import { ApiError } from '@/api/errors';
import { useWatchServerText } from '@/watch/useWatchServerText';

import { kidsActions, type LinkedVideo, type LinkedVideoAnswer, type YouTubeAskKind } from './api';
import { ItemPicture } from './ItemPicture';

const WATCH_PATH = '/watch';
const VIDEO = 'video';
/** 16:9, as the video's own thumbnail. */
const VIDEO_PICTURE = { width: 120, height: 68 };

/** What the Check page shows for a YouTube video link: the video, with
 *  a way to ask for it or its channel (or to watch it, once approved). */
export function YouTubeAnswer({ answer }: { answer: LinkedVideoAnswer }) {
  const { t } = useTranslation('kids');
  const serverText = useWatchServerText();

  return (
    <Box sx={{ mt: 3 }} aria-live="polite">
      {answer.video ? (
        <Alert severity="info">
          <AlertTitle>{t('check.youtube.title')}</AlertTitle>
          <VideoCard key={answer.video.video_id} video={answer.video} />
        </Alert>
      ) : (
        answer.problem && (
          <Alert severity="warning">
            <AlertTitle>{t('check.youtube.problem_title')}</AlertTitle>
            {serverText(answer.problem)}
          </Alert>
        )
      )}
    </Box>
  );
}

function VideoCard({ video }: { video: LinkedVideo }) {
  const { t } = useTranslation('kids');
  const serverText = useWatchServerText();
  // Asking does not check again: the card learns what was asked.
  const [asked, setAsked] = useState<YouTubeAskKind[]>([]);
  const ask = useMutation({
    mutationFn: kidsActions.askYouTube,
    onSuccess: (_, { kind }) => {
      setAsked((kinds) => [...kinds, kind]);
    },
  });
  const videoAsked = video.requested || asked.includes('video');
  const channelAsked = video.channel_requested || asked.includes('channel');
  const channel = video.channel_title ?? video.channel_id;
  // A video approved through its channel is found on the channel's page.
  const watchLink = video.channel_approved
    ? `${WATCH_PATH}#channel=${video.channel_id}`
    : `${WATCH_PATH}#video=${video.video_id}`;

  return (
    <Stack spacing={1.5} sx={{ mt: 1 }}>
      <Stack direction="row" spacing={1.5} sx={{ alignItems: 'flex-start' }}>
        <ItemPicture kind={VIDEO} url={video.thumbnail_url} wide={VIDEO_PICTURE} />
        <Box sx={{ minWidth: 0 }}>
          <Typography sx={{ fontWeight: 600, overflowWrap: 'anywhere' }}>{video.title}</Typography>
          <Typography variant="body2" color="text.secondary">
            {t('check.youtube.from', { channel })}
          </Typography>
        </Box>
      </Stack>
      {video.approved ? (
        <Box>
          <Button variant="contained" size="small" href={watchLink}>
            {t('check.youtube.watch')}
          </Button>
        </Box>
      ) : (
        <Stack
          direction="row"
          spacing={1}
          useFlexGap
          sx={{ flexWrap: 'wrap', alignItems: 'center' }}
        >
          {videoAsked ? (
            <Chip size="small" color="warning" label={t('check.youtube.asked_video')} />
          ) : (
            <Button
              variant="contained"
              size="small"
              loading={ask.isPending && ask.variables.kind === 'video'}
              disabled={ask.isPending}
              aria-label={t('check.youtube.ask_video_for', { title: video.title })}
              onClick={() => {
                ask.mutate({ kind: 'video', targetId: video.video_id });
              }}
            >
              {t('check.youtube.ask_video')}
            </Button>
          )}
          {!video.channel_approved &&
            (channelAsked ? (
              <Chip size="small" color="warning" label={t('check.youtube.asked_channel')} />
            ) : (
              <Button
                variant="outlined"
                size="small"
                loading={ask.isPending && ask.variables.kind === 'channel'}
                disabled={ask.isPending}
                aria-label={t('check.youtube.ask_channel_for', { channel })}
                onClick={() => {
                  ask.mutate({ kind: 'channel', targetId: video.channel_id });
                }}
              >
                {t('check.youtube.ask_channel')}
              </Button>
            ))}
        </Stack>
      )}
      {(videoAsked || channelAsked) && !video.approved && (
        <Typography variant="body2">{t('check.youtube.asked')}</Typography>
      )}
      {ask.error instanceof ApiError && (
        <Typography variant="body2" color="error">
          {serverText(ask.error)}
        </Typography>
      )}
    </Stack>
  );
}
