import Button from '@mui/material/Button';
import Dialog from '@mui/material/Dialog';
import DialogActions from '@mui/material/DialogActions';
import DialogContent from '@mui/material/DialogContent';
import DialogTitle from '@mui/material/DialogTitle';
import Stack from '@mui/material/Stack';
import useMediaQuery from '@mui/material/useMediaQuery';
import { useEffect } from 'react';

import { QueryState } from '@/components/QueryState';
import { Hint } from '@/components/SectionCard';

import { type TwitchChannel, type TwitchLabel, useChannelBroadcasts } from './api';
import { BroadcastTable } from './BroadcastTable';
import { useRefreshBroadcasts } from './broadcastRefresh';
import { useTwitchText } from './text';

/** One approved channel's past broadcasts (design "On each approved
 *  channel"). Opening it asks Twitch for the newest, while the list as
 *  last read shows. */
export function BroadcastsDialog({
  channel,
  labels,
  onClose,
}: {
  channel: TwitchChannel;
  labels: TwitchLabel[];
  onClose: () => void;
}) {
  const t = useTwitchText();
  const fullScreen = useMediaQuery('(max-width:600px)');
  const query = useChannelBroadcasts(channel.channel_id);
  const refresh = useRefreshBroadcasts();
  const { mutate } = refresh;
  useEffect(() => {
    mutate(channel.channel_id);
  }, [mutate, channel.channel_id]);
  return (
    <Dialog
      open
      onClose={onClose}
      aria-labelledby="twitch-broadcasts-title"
      fullWidth
      maxWidth="lg"
      fullScreen={fullScreen}
    >
      <DialogTitle id="twitch-broadcasts-title">
        {t('broadcasts.panel_title', { title: channel.display_name })}
      </DialogTitle>
      <DialogContent>
        <Stack spacing={2}>
          <Hint>{t('broadcasts.panel_intro', { title: channel.display_name })}</Hint>
          {refresh.isPending && <Hint>{t('broadcasts.asking')}</Hint>}
          <QueryState query={query}>
            {(data) => (
              <BroadcastTable
                tableId="twitch-channel-broadcasts"
                rows={data.broadcasts}
                labels={labels}
                canRemove
                emptyText={t('broadcasts.empty')}
              />
            )}
          </QueryState>
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t('broadcasts.close')}</Button>
      </DialogActions>
    </Dialog>
  );
}
