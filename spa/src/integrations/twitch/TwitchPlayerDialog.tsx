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
import { useEffect, useRef, useState } from 'react';

import type { ApiError } from '@/api/errors';
import { type PlayerKind, type PlayerRun, type ReportPlay, runPlayer } from '@/watch/player';

import { broadcastReasonText, reasonText } from './reasons';
import { useTwitchText } from './text';
import { twitchBroadcastPlayer, twitchPlayer } from './twitchPlayer';
import {
  type TwitchWatchBroadcast,
  type TwitchWatchChannel,
  twitchWatchActions,
  useTwitchBroadcastPoll,
  useTwitchChannelPoll,
} from './watchApi';

/** How long a past broadcast's player may stay silent before the page
 *  gives up on it (design "Subscriber-only broadcasts"): a subscriber-only
 *  one fires no player event at all (capture C13), while any other fires
 *  `ready` once loaded, before the child may need to tap Play. */
export const START_MS = 20_000;

/** One live channel in Twitch's player (design "The Watch page"). While it
 *  plays, the page asks OptiGate for the channel's decision every
 *  `pollSeconds` and takes the player away on a deny, showing why; that
 *  works even if the player's own script fails. At every poll, and on the
 *  player's ready, play and playing events, it checks the player is still
 *  on this channel: anything else closes it and goes into Activity. */
export function TwitchPlayerDialog({
  channel,
  pollSeconds,
  onClose,
}: {
  channel: TwitchWatchChannel;
  pollSeconds: number;
  onClose: () => void;
}) {
  const t = useTwitchText();
  const poll = useTwitchChannelPoll(channel.channel_id, pollSeconds);
  const channelId = channel.channel_id;
  const live = poll.data ?? channel;
  return (
    <TwitchPlayerWindow
      title={channel.display_name}
      about={[live.title, live.category_name].filter(Boolean).join(' · ')}
      kind={twitchPlayer}
      itemId={channel.login}
      poll={poll}
      denied={(data) => reasonText(t, data)}
      text={{
        loading: t('watch.player.loading'),
        failed: t('watch.player.failed'),
        unapproved: t('watch.player.unapproved'),
        checkFailed: t('watch.player.check_failed'),
        notFound: t('watch.reason.tw_not_approved'),
      }}
      report={(id, event, position) => {
        void (event === 'unapproved'
          ? twitchWatchActions.event(channelId, event, null, id)
          : twitchWatchActions.event(channelId, event, position));
      }}
      onClose={onClose}
    />
  );
}

/** One approved past broadcast in Twitch's player (internal #332, design "Inside
 *  the player"). As for a live channel, plus: when it ends, the player is
 *  taken away before Twitch's own "Up Next" plays another video; and one
 *  whose player fired no event within START_MS is taken away, reported,
 *  and said to be for subscribers only, most likely. */
export function BroadcastPlayerDialog({
  broadcast,
  channel,
  pollSeconds,
  onClose,
}: {
  broadcast: TwitchWatchBroadcast;
  channel: TwitchWatchChannel;
  pollSeconds: number;
  onClose: () => void;
}) {
  const t = useTwitchText();
  const poll = useTwitchBroadcastPoll(broadcast.video_id, pollSeconds);
  const { channel_id: channelId, video_id: videoId } = broadcast;
  return (
    <TwitchPlayerWindow
      title={broadcast.title}
      about={channel.display_name}
      kind={twitchBroadcastPlayer}
      itemId={videoId}
      poll={poll}
      denied={(data) => broadcastReasonText(t, data, channel.display_name)}
      text={{
        loading: t('watch.broadcasts.player.loading'),
        failed: t('watch.broadcasts.player.failed'),
        unapproved: t('watch.broadcasts.player.unapproved'),
        checkFailed: t('watch.broadcasts.player.check_failed'),
        notFound: t('watch.broadcasts.player.not_found'),
        ended: t('watch.broadcasts.player.ended'),
        wontPlay: t('watch.broadcasts.player.wont_play'),
      }}
      report={(id, event, position) => {
        void (event === 'unapproved'
          ? twitchWatchActions.event(channelId, event, null, id, videoId)
          : twitchWatchActions.event(channelId, event, position, undefined, videoId));
      }}
      onWontPlay={() => {
        void twitchWatchActions.wontPlay(videoId);
      }}
      onClose={onClose}
    />
  );
}

interface PollResult<T> {
  data: T | undefined;
  dataUpdatedAt: number;
  isError: boolean;
  error: unknown;
}

/** The player window both dialogs share: it runs `kind` for `itemId` and
 *  checks it against each answer of `poll`. With `text.ended`, the
 *  player is taken away when what it plays ends; with `onWontPlay`, also
 *  when it fired no event within START_MS. */
function TwitchPlayerWindow<T extends { playable: boolean }>({
  title,
  about,
  kind,
  itemId,
  poll,
  denied,
  text,
  report,
  onWontPlay,
  onClose,
}: {
  title: string;
  about: string;
  kind: PlayerKind;
  itemId: string;
  poll: PollResult<T>;
  denied: (data: T) => string;
  text: {
    loading: string;
    failed: string;
    unapproved: string;
    checkFailed: string;
    /** The poll's 404: it's no longer on the child's list. */
    notFound: string;
    ended?: string;
    wontPlay?: string;
  };
  report: ReportPlay;
  onWontPlay?: () => void;
  onClose: () => void;
}) {
  const t = useTwitchText();
  const fullScreen = useMediaQuery('(max-width:600px)');
  // A callback ref into state: the Dialog's content mounts in a portal
  // after this component's first effect (as PlayerDialog).
  const [host, setHost] = useState<HTMLDivElement | null>(null);
  const [stopped, setStopped] = useState<{ text: string; severity: 'info' | 'warning' } | null>(
    null,
  );
  const run = useRef<PlayerRun | null>(null);

  useEffect(() => {
    if (!host) return undefined;
    const mount = document.createElement('div');
    // Twitch's player puts its frame inside the element it is given,
    // where YouTube's replaces it, so the element must fill the box;
    // otherwise the frame is a short strip at the top.
    mount.style.width = '100%';
    mount.style.height = '100%';
    host.appendChild(mount);
    let starting: number | undefined;
    const stop = (message: string, severity: 'info' | 'warning' = 'warning') => {
      window.clearTimeout(starting);
      setStopped((already) => already ?? { text: message, severity });
    };
    // Any event from the player, `ready` included, means it isn't a
    // subscriber-only broadcast: the timer stops.
    const watched: PlayerKind = {
      load: () => kind.load(),
      create: (into, item, callbacks) =>
        kind.create(into, item, {
          ...callbacks,
          onState: (shown, state) => {
            window.clearTimeout(starting);
            callbacks.onState(shown, state);
          },
        }),
    };
    run.current = runPlayer(
      watched,
      mount,
      { id: itemId, start: 0 },
      report,
      () => {
        stop(text.failed);
      },
      {
        onClosed: () => {
          stop(text.unapproved);
        },
        ...(text.ended
          ? {
              onEnded: () => {
                stop(text.ended ?? '', 'info');
              },
            }
          : {}),
      },
    );
    const current = run.current;
    if (onWontPlay && text.wontPlay) {
      const wontPlay = text.wontPlay;
      // Stopping unmounts the host, and the clean-up below stops the run.
      starting = window.setTimeout(() => {
        onWontPlay();
        stop(wontPlay);
      }, START_MS);
    }

    return () => {
      window.clearTimeout(starting);
      current();
      run.current = null;
      mount.remove();
    };
    // `text`, `report` and the callbacks are new each render; the player
    // is made once per item.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [host, kind, itemId]);

  // Each answer: a deny takes the player away (unmounting the host stops
  // it); an allow checks the player is still on this item.
  useEffect(() => {
    if (stopped) return;
    if (poll.isError) {
      const error = poll.error as ApiError | null;
      setStopped({
        text: error?.status === 404 ? text.notFound : text.checkFailed,
        severity: 'warning',
      });
    } else if (poll.data && !poll.data.playable) {
      setStopped({ text: denied(poll.data), severity: 'warning' });
    } else if (poll.data) {
      run.current?.check();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [poll.data, poll.dataUpdatedAt, poll.isError, stopped]);

  return (
    <Dialog
      open
      fullScreen={fullScreen}
      fullWidth
      maxWidth="md"
      onClose={onClose}
      aria-labelledby="twitch-player-title"
    >
      <DialogTitle id="twitch-player-title">{title}</DialogTitle>
      <DialogContent>
        {stopped ? (
          <Alert severity={stopped.severity}>{stopped.text}</Alert>
        ) : (
          <Box
            sx={{ position: 'relative', width: '100%', aspectRatio: '16 / 9', maxHeight: '75vh' }}
          >
            {/* Shown until Twitch's player draws over it. */}
            <Box role="status" sx={{ position: 'absolute', inset: 0, display: 'grid' }}>
              <Skeleton variant="rectangular" sx={{ gridArea: '1 / 1', height: '100%' }} />
              <Typography color="text.secondary" sx={{ gridArea: '1 / 1', placeSelf: 'center' }}>
                {text.loading}
              </Typography>
            </Box>
            <Box
              ref={setHost}
              data-testid="twitch-player"
              sx={{
                position: 'absolute',
                inset: 0,
                '& iframe': { width: '100%', height: '100%', border: 0, position: 'relative' },
              }}
            />
          </Box>
        )}
        {about && (
          <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
            {about}
          </Typography>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t('watch.player.close')}</Button>
      </DialogActions>
    </Dialog>
  );
}
