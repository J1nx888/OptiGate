import Alert from '@mui/material/Alert';
import Avatar from '@mui/material/Avatar';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Checkbox from '@mui/material/Checkbox';
import Chip from '@mui/material/Chip';
import Snackbar from '@mui/material/Snackbar';
import Stack from '@mui/material/Stack';
import Typography from '@mui/material/Typography';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { ApiError } from '@/api/errors';
import type { Notice } from '@/api/types';
import { ListSkeleton } from '@/watch/Loading';
import { formatDuration, formatPosted } from '@/watch/format';
import type { WatchSectionProps } from '@/watch/sections';
import { useWatchServerText } from '@/watch/useWatchServerText';

import { broadcastReasonText, reasonText } from './reasons';
import { useTwitchText } from './text';
import { BroadcastPlayerDialog, TwitchPlayerDialog } from './TwitchPlayerDialog';
import { TwitchSearch } from './TwitchSearch';
import {
  type TwitchWatchBroadcast,
  type TwitchWatchChannel,
  twitchWatchActions,
  twitchWatchKeys,
  useTwitchBroadcastsQuery,
  useTwitchChannelsQuery,
  useTwitchRequestsQuery,
} from './watchApi';

/** Twitch's section of the Watch page (design "The Watch page"): why
 *  nothing plays here, or the viewer's approved channels, live and
 *  playable ones first; a refused stream says why, and one a label or a
 *  blocked category refused can be asked for. Each channel's past
 *  broadcasts open under it (internal #332). Channel search, when a
 *  parent has switched it on, sits above them. The page's address never
 *  changes, so it carries nothing about the child (C3). */
export function TwitchSection({ availability }: WatchSectionProps) {
  const { t: wt } = useTranslation('watch');
  const t = useTwitchText();
  const { reason, blocked_by: blockedBy } = availability;

  if (reason === 'unknown' || reason === 'needs_bump') {
    return <Alert severity="warning">{wt(`not_ready.${reason}`)}</Alert>;
  }
  if (reason) {
    return (
      <Alert severity="warning">
        {reason === 'blocked_now' && blockedBy
          ? t(`watch.not_ready.blocked_by.${blockedBy.kind}`, { name: blockedBy.name })
          : t(`watch.not_ready.${reason}`)}
      </Alert>
    );
  }
  return <TwitchHome />;
}

export function TwitchLabel() {
  const t = useTwitchText();
  return t('watch.tab');
}

function TwitchHome() {
  const { t: wt } = useTranslation('watch');
  const t = useTwitchText();
  const serverText = useWatchServerText();
  const queryClient = useQueryClient();
  const channels = useTwitchChannelsQuery();
  const [playing, setPlaying] = useState<TwitchWatchChannel | null>(null);
  const [playingBroadcast, setPlayingBroadcast] = useState<{
    broadcast: TwitchWatchBroadcast;
    channel: TwitchWatchChannel;
  } | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [searchOpen, setSearchOpen] = useState(false);
  // A search result already approved: its row, once the list is back.
  const [goTo, setGoTo] = useState<string | null>(null);

  useEffect(() => {
    if (!goTo || searchOpen || !channels.data) return;
    document.getElementById(rowId(goTo))?.focus();
    setGoTo(null);
  }, [goTo, searchOpen, channels.data]);

  const ask = useMutation<Notice, ApiError, string>({
    mutationFn: twitchWatchActions.ask,
    onSuccess: async (notice) => {
      setToast(serverText(notice));
      await queryClient.invalidateQueries({ queryKey: ['watch', 'twitch'] });
    },
    onError: (error) => {
      setToast(serverText(error));
    },
  });

  let body;
  if (channels.isPending) {
    body = <ListSkeleton />;
  } else if (channels.isError) {
    body = <Alert severity="error">{wt('errors.generic')}</Alert>;
  } else if (channels.data.channels.length === 0) {
    body = <Alert severity="info">{t('watch.empty')}</Alert>;
  } else {
    body = (
      <Stack component="ul" spacing={1} sx={{ listStyle: 'none', p: 0, m: 0 }}>
        {channels.data.channels.map((channel) => (
          <ChannelRow
            key={channel.channel_id}
            channel={channel}
            busy={ask.isPending}
            onWatch={() => {
              setPlaying(channel);
            }}
            onAsk={() => {
              ask.mutate(channel.channel_id);
            }}
            onWatchBroadcast={(broadcast) => {
              setPlayingBroadcast({ broadcast, channel });
            }}
            onToast={setToast}
          />
        ))}
      </Stack>
    );
  }

  return (
    <>
      <TwitchSearch
        open={searchOpen}
        onOpen={() => {
          setSearchOpen(true);
        }}
        onClose={() => {
          setSearchOpen(false);
        }}
        onGoTo={setGoTo}
        onToast={setToast}
      />
      {!searchOpen && (
        <>
          <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
            {t('watch.title')}
          </Typography>
          {body}
        </>
      )}
      <TwitchRequests onToast={setToast} />
      {playing && channels.data && (
        <TwitchPlayerDialog
          channel={playing}
          pollSeconds={channels.data.poll_seconds}
          onClose={() => {
            setPlaying(null);
            void queryClient.invalidateQueries({ queryKey: twitchWatchKeys.channels });
          }}
        />
      )}
      {playingBroadcast && channels.data && (
        <BroadcastPlayerDialog
          broadcast={playingBroadcast.broadcast}
          channel={playingBroadcast.channel}
          pollSeconds={channels.data.poll_seconds}
          onClose={() => {
            setPlayingBroadcast(null);
            // One that wouldn't play has left the list.
            void queryClient.invalidateQueries({
              queryKey: twitchWatchKeys.broadcasts(playingBroadcast.channel.channel_id),
            });
          }}
        />
      )}
      <Snackbar
        open={toast !== null}
        autoHideDuration={6000}
        onClose={() => {
          setToast(null);
        }}
        message={toast}
      />
    </>
  );
}

const rowId = (channelId: string) => `twitch-channel-${channelId}`;

function ChannelRow({
  channel,
  busy,
  onWatch,
  onAsk,
  onWatchBroadcast,
  onToast,
}: {
  channel: TwitchWatchChannel;
  busy: boolean;
  onWatch: () => void;
  onAsk: () => void;
  onWatchBroadcast: (broadcast: TwitchWatchBroadcast) => void;
  onToast: (text: string) => void;
}) {
  const t = useTwitchText();
  const [pastOpen, setPastOpen] = useState(false);
  const status = channel.live === null ? 'unknown' : channel.live ? 'live' : 'offline';
  const about = [
    channel.title,
    channel.no_category ? t('watch.no_category') : channel.category_name,
  ].filter(Boolean);
  // An offline channel says only that: "isn't live" adds nothing.
  const why = channel.playable || channel.reason === 'tw_not_live' ? null : reasonText(t, channel);
  return (
    <Box
      component="li"
      id={rowId(channel.channel_id)}
      tabIndex={-1}
      sx={{
        display: 'flex',
        flexWrap: 'wrap',
        alignItems: 'center',
        gap: 1.5,
        p: 1.5,
        border: 1,
        borderColor: 'divider',
        borderRadius: 1,
      }}
    >
      <Avatar src={channel.picture_url ?? undefined} alt="" />
      <Box sx={{ flex: '1 1 14rem', minWidth: 0 }}>
        <Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
          <Typography variant="subtitle1" component="h3">
            {channel.display_name}
          </Typography>
          <Chip
            size="small"
            color={status === 'live' ? 'error' : 'default'}
            label={t(`watch.${status}`)}
          />
        </Stack>
        {about.length > 0 && (
          <Typography variant="body2" color="text.secondary">
            {about.join(' · ')}
          </Typography>
        )}
        {why && <Typography variant="body2">{why}</Typography>}
        {channel.asked && (
          <Typography variant="body2" color="text.secondary">
            {t(`watch.asked.${channel.asked}`)}
          </Typography>
        )}
      </Box>
      {channel.playable ? (
        <Button
          variant="contained"
          aria-label={t('watch.watch_named', { name: channel.display_name })}
          onClick={onWatch}
        >
          {t('watch.watch')}
        </Button>
      ) : (
        channel.can_ask &&
        channel.asked !== 'pending' && (
          <Button
            disabled={busy}
            aria-label={t('watch.ask_named', { name: channel.display_name })}
            onClick={onAsk}
          >
            {t('watch.ask')}
          </Button>
        )
      )}
      <Box sx={{ flexBasis: '100%' }}>
        <Button
          size="small"
          aria-expanded={pastOpen}
          aria-label={t(pastOpen ? 'watch.broadcasts.hide_named' : 'watch.broadcasts.show_named', {
            name: channel.display_name,
          })}
          onClick={() => {
            setPastOpen((open) => !open);
          }}
        >
          {t(pastOpen ? 'watch.broadcasts.hide' : 'watch.broadcasts.show')}
        </Button>
        {pastOpen && (
          <BroadcastList channel={channel} onWatch={onWatchBroadcast} onToast={onToast} />
        )}
      </Box>
    </Box>
  );
}

/** The most past broadcasts asked for together (broadcast_admin.MAX_BATCH). */
const MAX_ASK = 10;

/** A channel's past broadcasts, newest first (internal #332, design "What the
 *  child sees"): the approved ones can be watched; the others are marked
 *  so, and a parent can be asked for one, or for several ticked ones as
 *  one request (step 8). One Twitch no longer has, or that wouldn't
 *  play, isn't listed. */
function BroadcastList({
  channel,
  onWatch,
  onToast,
}: {
  channel: TwitchWatchChannel;
  onWatch: (broadcast: TwitchWatchBroadcast) => void;
  onToast: (text: string) => void;
}) {
  const { t: wt, i18n } = useTranslation('watch');
  const t = useTwitchText();
  const serverText = useWatchServerText();
  const queryClient = useQueryClient();
  const broadcasts = useTwitchBroadcastsQuery(channel.channel_id);
  const [picked, setPicked] = useState<string[]>([]);
  const asked = async (notice: Notice) => {
    onToast(serverText(notice));
    await queryClient.invalidateQueries({ queryKey: ['watch', 'twitch'] });
  };
  const ask = useMutation<Notice, ApiError, string>({
    mutationFn: twitchWatchActions.askBroadcast,
    onSuccess: asked,
    onError: (error) => {
      onToast(serverText(error));
    },
  });
  const askSeveral = useMutation<Notice, ApiError, string[]>({
    mutationFn: twitchWatchActions.askBroadcasts,
    onSuccess: async (notice) => {
      setPicked([]);
      await asked(notice);
    },
    onError: (error) => {
      onToast(serverText(error));
    },
  });
  const busy = ask.isPending || askSeveral.isPending;

  if (broadcasts.isPending) return <ListSkeleton />;
  if (broadcasts.isError) return <Alert severity="error">{wt('errors.generic')}</Alert>;
  if (broadcasts.data.length === 0) {
    return (
      <Typography variant="body2" color="text.secondary">
        {t('watch.broadcasts.empty')}
      </Typography>
    );
  }
  const askable = (b: TwitchWatchBroadcast) => b.can_ask && b.asked !== 'pending';
  // Only ones still askable count: one approved or asked for meanwhile
  // drops out.
  const ticked = picked.filter((id) =>
    broadcasts.data.some((b) => b.video_id === id && askable(b)),
  );
  return (
    <>
      {ticked.length > 0 && (
        <Stack
          direction="row"
          spacing={1.5}
          useFlexGap
          sx={{ mt: 1, flexWrap: 'wrap', alignItems: 'center' }}
        >
          <Button
            variant="contained"
            disabled={busy}
            onClick={() => {
              askSeveral.mutate(ticked);
            }}
          >
            {t('watch.broadcasts.ask_several', { count: ticked.length })}
          </Button>
          <Typography variant="body2" color="text.secondary">
            {t('watch.broadcasts.ask_limit', { max: MAX_ASK })}
          </Typography>
        </Stack>
      )}
      <Stack
        component="ul"
        spacing={1}
        aria-label={t('watch.broadcasts.list_named', { name: channel.display_name })}
        sx={{ listStyle: 'none', p: 0, m: 0, mt: 1 }}
      >
        {broadcasts.data.map((broadcast) => {
          const when = [
            formatPosted(broadcast.created_at, i18n.language),
            formatDuration(broadcast.duration_s),
          ].filter(Boolean);
          let status = null;
          if (broadcast.asked && !broadcast.playable) {
            status = t(`watch.asked.${broadcast.asked}`);
          } else if (!broadcast.approved) {
            status = t('watch.broadcasts.not_approved');
          } else if (!broadcast.playable) {
            status = broadcastReasonText(t, broadcast, channel.display_name);
          }
          return (
            <Box
              component="li"
              key={broadcast.video_id}
              sx={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 1.5 }}
            >
              {askable(broadcast) && (
                <Checkbox
                  checked={ticked.includes(broadcast.video_id)}
                  disabled={!ticked.includes(broadcast.video_id) && ticked.length >= MAX_ASK}
                  slotProps={{
                    input: {
                      'aria-label': t('watch.broadcasts.tick_named', { title: broadcast.title }),
                    },
                  }}
                  onChange={(e) => {
                    const others = ticked.filter((id) => id !== broadcast.video_id);
                    setPicked(e.target.checked ? [...others, broadcast.video_id] : others);
                  }}
                  sx={{ p: 0.5 }}
                />
              )}
              {broadcast.thumbnail_url && (
                <Box
                  component="img"
                  src={broadcast.thumbnail_url}
                  alt=""
                  loading="lazy"
                  sx={{ width: 160, aspectRatio: '16 / 9', borderRadius: 1, objectFit: 'cover' }}
                />
              )}
              <Box sx={{ flex: '1 1 12rem', minWidth: 0 }}>
                <Typography variant="subtitle2" component="h4">
                  {broadcast.title}
                </Typography>
                {when.length > 0 && (
                  <Typography variant="body2" color="text.secondary">
                    {when.join(' · ')}
                  </Typography>
                )}
                {broadcast.categories.length > 0 && (
                  <Typography variant="body2" color="text.secondary">
                    {t('watch.broadcasts.played', { categories: broadcast.categories.join(', ') })}
                  </Typography>
                )}
                {broadcast.description && <Description text={broadcast.description} />}
                {status && <Typography variant="body2">{status}</Typography>}
              </Box>
              {broadcast.playable && (
                <Button
                  variant="contained"
                  aria-label={t('watch.broadcasts.watch_named', { title: broadcast.title })}
                  onClick={() => {
                    onWatch(broadcast);
                  }}
                >
                  {t('watch.watch')}
                </Button>
              )}
              {askable(broadcast) && (
                <Button
                  disabled={busy}
                  aria-label={t('watch.broadcasts.ask_named', { title: broadcast.title })}
                  onClick={() => {
                    ask.mutate(broadcast.video_id);
                  }}
                >
                  {t('watch.ask')}
                </Button>
              )}
            </Box>
          );
        })}
      </Stack>
    </>
  );
}

const COLOR = { pending: 'default', approved: 'success', declined: 'warning' } as const;

/** A broadcast's description, cut to three lines until More is tapped. */
function Description({ text }: { text: string }) {
  const t = useTwitchText();
  const [open, setOpen] = useState(false);
  return (
    <Box>
      <Typography
        variant="body2"
        sx={{
          whiteSpace: 'pre-line',
          overflowWrap: 'anywhere',
          ...(open
            ? {}
            : {
                display: '-webkit-box',
                WebkitLineClamp: 3,
                WebkitBoxOrient: 'vertical',
                overflow: 'hidden',
              }),
        }}
      >
        {text}
      </Typography>
      <Button
        size="small"
        sx={{ px: 0, minWidth: 0 }}
        aria-expanded={open}
        onClick={() => {
          setOpen((was) => !was);
        }}
      >
        {t(open ? 'watch.broadcasts.less' : 'watch.broadcasts.more')}
      </Button>
    </Box>
  );
}

/** The viewer's stream requests, under the channels; nothing when there
 *  are none. A waiting one can be cancelled, an answered one dismissed. */
function TwitchRequests({ onToast }: { onToast: (t: string) => void }) {
  const { t: wt } = useTranslation('watch');
  const t = useTwitchText();
  const serverText = useWatchServerText();
  const queryClient = useQueryClient();
  const requests = useTwitchRequestsQuery();
  const done = {
    onSuccess: async (notice: Notice) => {
      onToast(serverText(notice));
      await queryClient.invalidateQueries({ queryKey: ['watch', 'twitch'] });
    },
    onError: (error: ApiError) => {
      onToast(serverText(error));
    },
  };
  const cancel = useMutation<Notice, ApiError, number>({
    mutationFn: twitchWatchActions.cancelRequest,
    ...done,
  });
  const dismiss = useMutation<Notice, ApiError, number>({
    mutationFn: twitchWatchActions.dismissRequest,
    ...done,
  });
  const dismissAll = useMutation<Notice, ApiError>({
    mutationFn: twitchWatchActions.dismissAnswered,
    ...done,
  });
  const items = requests.data ?? [];
  if (items.length === 0) return null;
  const busy = cancel.isPending || dismiss.isPending || dismissAll.isPending;
  const answered = items.filter((r) => r.status !== 'pending').length;

  return (
    <Box component="section" aria-labelledby="twitch-requests-title" sx={{ mt: 3 }}>
      <Stack
        direction="row"
        spacing={1}
        useFlexGap
        sx={{ alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', mb: 1 }}
      >
        <Typography id="twitch-requests-title" variant="h6" component="h2">
          {t('watch.requests_title')}
        </Typography>
        {answered > 1 && (
          <Button
            size="small"
            disabled={busy}
            onClick={() => {
              dismissAll.mutate();
            }}
          >
            {wt('requests.dismiss_all')}
          </Button>
        )}
      </Stack>
      <Stack component="ul" spacing={1} sx={{ listStyle: 'none', p: 0, m: 0 }}>
        {items.map((r) => (
          <Box
            component="li"
            key={r.id}
            sx={{
              display: 'flex',
              flexWrap: 'wrap',
              alignItems: 'center',
              gap: 1,
              p: 1.5,
              border: 1,
              borderColor: 'divider',
              borderRadius: 1,
            }}
          >
            <Box sx={{ flex: '1 1 14rem', minWidth: 0 }}>
              <Typography variant="subtitle2" component="h3">
                {r.title}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                {[r.channel_title, r.category_name, ...r.labels].filter(Boolean).join(' · ')}
              </Typography>
              {r.parent_note && (
                <Typography variant="body2">
                  {wt('requests.note', { note: r.parent_note })}
                </Typography>
              )}
            </Box>
            <Chip size="small" color={COLOR[r.status]} label={wt(`requests.status.${r.status}`)} />
            {r.status === 'pending' ? (
              <Button
                size="small"
                color="error"
                disabled={busy}
                aria-label={wt('requests.cancel_named', { title: r.title })}
                onClick={() => {
                  cancel.mutate(r.id);
                }}
              >
                {wt('requests.cancel')}
              </Button>
            ) : (
              <Button
                size="small"
                disabled={busy}
                aria-label={wt('requests.dismiss_named', { title: r.title })}
                onClick={() => {
                  dismiss.mutate(r.id);
                }}
              >
                {wt('requests.dismiss')}
              </Button>
            )}
          </Box>
        ))}
      </Stack>
    </Box>
  );
}
