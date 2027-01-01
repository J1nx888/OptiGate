import Alert from '@mui/material/Alert';
import Button from '@mui/material/Button';
import Paper from '@mui/material/Paper';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';

import type { ApiError } from '@/api/errors';
import type { Notice } from '@/api/types';

import { type LiveCheck, type RequestKind, watchActions, watchKeys } from './api';
import { useWatchServerText } from './useWatchServerText';
import { VideoCard } from './VideoCard';
import { VideoGrid } from './VideoGrid';

/** On a channel whose live streams are off for the viewer (internal #310):
 *  look for streams on air or coming up only when asked (it costs quota),
 *  then ask for one of them, or for all of the channel's live streams. */
export function LiveStreamsNote({
  channelId,
  asked,
  onToast,
}: {
  channelId: string;
  /** All live streams from the channel were asked for already. */
  asked: boolean;
  onToast: (text: string) => void;
}) {
  const { t } = useTranslation('watch');
  const serverText = useWatchServerText();
  const queryClient = useQueryClient();
  const check = useMutation<LiveCheck, ApiError>({
    mutationFn: () => watchActions.liveCheck(channelId),
  });
  const ask = useMutation<Notice, ApiError, { kind: RequestKind; target_id: string }>({
    mutationFn: watchActions.request,
    onSuccess: async (notice) => {
      onToast(serverText(notice));
      // Mark what was asked for; the page's own list knows the rest.
      check.reset();
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: watchKeys.requests }),
        queryClient.invalidateQueries({ queryKey: ['watch', 'channel', channelId] }),
      ]);
      check.mutate();
    },
    onError: (error) => {
      onToast(serverText(error));
    },
  });
  const allAsked = asked || check.data?.live_requested === true;

  const askAll = (
    <Button
      size="small"
      disabled={allAsked || ask.isPending}
      onClick={() => {
        ask.mutate({ kind: 'live', target_id: channelId });
      }}
    >
      {allAsked ? t('live_off.asked_all') : t('live_off.ask_all')}
    </Button>
  );

  return (
    <Paper variant="outlined" sx={{ p: 2, mb: 2 }}>
      <Stack
        direction={{ xs: 'column', sm: 'row' }}
        spacing={1}
        sx={{ alignItems: { sm: 'center' }, justifyContent: 'space-between' }}
      >
        <Typography>{t('live_off.note')}</Typography>
        {!check.data && (
          <Button
            variant="outlined"
            disabled={check.isPending}
            onClick={() => {
              check.mutate();
            }}
          >
            {check.isPending ? t('live_off.checking') : t('live_off.check')}
          </Button>
        )}
      </Stack>
      {check.isError && (
        <Alert severity="info" sx={{ mt: 1.5 }}>
          {serverText(check.error)}
        </Alert>
      )}
      {check.data?.streams.length === 0 && (
        <Alert severity="info" sx={{ mt: 1.5 }}>
          {t('live_off.none')}
        </Alert>
      )}
      {check.data && check.data.streams.length > 0 && (
        <VideoGrid>
          {check.data.streams.map((s) => (
            <VideoCard
              key={s.video_id}
              video={s}
              actions={
                <Button
                  size="small"
                  variant="contained"
                  disabled={s.requested || s.approved || ask.isPending}
                  onClick={() => {
                    ask.mutate({ kind: 'video', target_id: s.video_id });
                  }}
                >
                  {s.approved
                    ? t('live_off.allowed')
                    : s.requested
                      ? t('video.asked')
                      : t('live_off.ask')}
                </Button>
              }
            />
          ))}
        </VideoGrid>
      )}
      {(check.data !== undefined || asked) && (
        <Stack
          direction={{ xs: 'column', sm: 'row' }}
          spacing={1}
          sx={{ mt: 1.5, alignItems: { sm: 'center' }, justifyContent: 'space-between' }}
        >
          <Typography variant="body2" color="text.secondary">
            {t('live_off.all_hint')}
          </Typography>
          {askAll}
        </Stack>
      )}
    </Paper>
  );
}
