import Alert from '@mui/material/Alert';
import Avatar from '@mui/material/Avatar';
import Box from '@mui/material/Box';
import Button from '@mui/material/Button';
import Chip from '@mui/material/Chip';
import Snackbar from '@mui/material/Snackbar';
import Stack from '@mui/material/Stack';
import Tab from '@mui/material/Tab';
import Tabs from '@mui/material/Tabs';
import TextField from '@mui/material/TextField';
import ToggleButton from '@mui/material/ToggleButton';
import ToggleButtonGroup from '@mui/material/ToggleButtonGroup';
import Typography from '@mui/material/Typography';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';

import type { ApiError } from '@/api/errors';
import type { Notice } from '@/api/types';

import {
  type Catalog,
  changeLoadedVideo,
  type Channel,
  type ChannelList,
  type DateSort,
  type HomeList,
  type Me,
  refreshLoadedVideo,
  type SearchResponse,
  useCatalogQuery,
  useCatalogSearchQuery,
  useChannelQuery,
  useChannelSummaryQuery,
  useHomeVideosQuery,
  useRequestsQuery,
  type Video,
  watchActions,
} from './api';
import { DoneIcon, ManageIcon, RequestsIcon } from './icons';
import { VideoGridSkeleton } from './Loading';
import { ManagePanel } from './ManagePanel';
import { LiveStreamsNote } from './LiveStreamsNote';
import { PagedVideos } from './PagedVideos';
import { PlayerDialog } from './PlayerDialog';
import { RequestsPage } from './RequestsCard';
import { sortByDate } from './sort';
import { SortSelect } from './SortSelect';
import { useWatchServerText } from './useWatchServerText';
import { PlayableCard } from './PlayableCard';
import { VideoCard } from './VideoCard';
import { DescriptionButton, VideoDescription } from './VideoDescription';
import { VideoGrid } from './VideoGrid';
import type { WatchSectionProps } from './sections';
import { YouTubeResults } from './YouTubeResults';

type SearchMode = 'mine' | 'youtube';
const SEARCH_MODES: readonly SearchMode[] = ['mine', 'youtube'];

/** YouTube's section of the Watch page: why nothing plays here, or the
 *  viewer's approved channels and videos, search and requests. */
export function YouTubeSection({ me, availability }: WatchSectionProps) {
  const { t } = useTranslation('watch');
  const { reason, blocked_by: blockedBy } = availability;

  if (reason) {
    return (
      <Alert severity="warning">
        {reason === 'blocked_now' && blockedBy
          ? t(`not_ready.blocked_by.${blockedBy.kind}`, { name: blockedBy.name })
          : t(`not_ready.${reason}`)}
      </Alert>
    );
  }

  return <WatchHome me={me} />;
}

export function YouTubeLabel() {
  const { t } = useTranslation('watch');
  return t('sections.youtube');
}

/**
 * The Kids Dashboard's "New for you" links here as `/watch#channel=<id>`
 * or `/watch#video=<id>` (internal #224): the channel opens, or the video
 * plays, once it is found among this person's own approvals. Anything
 * else is ignored.
 */
const ARRIVAL = /^#(channel|video)=([A-Za-z0-9_-]{1,64})$/;

function readArrival(): { kind: string; id: string } | null {
  const [, kind, id] = ARRIVAL.exec(window.location.hash) ?? [];

  if (!kind || !id) return null;

  // Used once: a reload or the back button must not open it again.
  window.history.replaceState(null, '', window.location.pathname + window.location.search);

  return { kind, id };
}

function useArrival(
  catalog: Catalog | undefined,
  onChannel: (channel: Channel) => void,
  onPlay: (video: Video) => void,
) {
  const [arrival] = useState(readArrival);
  const done = useRef(false);

  useEffect(() => {
    if (!arrival || !catalog || done.current) return;

    done.current = true;

    if (arrival.kind === 'channel') {
      const channel = catalog.channels.find((c) => c.channel_id === arrival.id);
      if (channel) onChannel(channel);
    } else {
      const video = catalog.approved_videos.find((v) => v.video_id === arrival.id);
      if (video) onPlay(video);
    }
  }, [arrival, catalog, onChannel, onPlay]);
}

function WatchHome({ me }: { me: Me }) {
  const { t } = useTranslation('watch');
  const serverText = useWatchServerText();
  const queryClient = useQueryClient();
  const [playing, setPlaying] = useState<Video | null>(null);
  const [channel, setChannel] = useState<Channel | null>(null);
  const [mode, setMode] = useState<SearchMode>('mine');
  const [draft, setDraft] = useState('');
  const [query, setQuery] = useState('');
  const [toast, setToast] = useState<string | null>(null);
  const [managing, setManaging] = useState(false);
  // "My requests" is a page of its own, not a list under every video.
  const [showRequests, setShowRequests] = useState(false);
  // Kept here so the choice survives a visit to a channel or a search.
  const [homeSort, setHomeSort] = useState<'newest' | 'oldest'>('newest');
  const [homeTab, setHomeTab] = useState<HomeTab>('recent');
  const youtube = useMutation<SearchResponse, ApiError, string>({
    mutationFn: watchActions.youtubeSearch,
    onError: (error) => {
      setToast(serverText(error));
    },
  });
  const search = me.search;
  const youtubeAllowed = search?.enabled === true;
  const requests = useRequestsQuery();
  const waiting = requests.data?.filter((r) => r.status === 'pending').length ?? 0;

  const submit = () => {
    const q = draft.trim();
    setChannel(null);
    setManaging(false);
    setShowRequests(false);
    setQuery(q);
    if (mode === 'youtube' && q) youtube.mutate(q);
  };
  // One of today's searches again: answered from the saved copy, so it
  // doesn't use up a search.
  const again = (q: string) => {
    setDraft(q);
    setChannel(null);
    setManaging(false);
    setShowRequests(false);
    setQuery(q);
    youtube.mutate(q);
  };
  const today = youtube.data?.search.today ?? search?.today ?? [];
  const atHome = !query && !channel && !showRequests;
  // Manage also works inside a channel: there it hides single videos.
  const inChannel = !query && !showRequests && channel !== null;
  const clear = () => {
    setDraft('');
    setQuery('');
    youtube.reset();
  };

  let body;
  if (showRequests) {
    body = (
      <RequestsPage
        onBack={() => {
          setShowRequests(false);
        }}
        onToast={setToast}
      />
    );
  } else if (query && mode === 'youtube') {
    body = youtube.data ? (
      <YouTubeResults response={youtube.data} onPlay={setPlaying} onToast={setToast} />
    ) : youtube.isPending ? (
      <VideoGridSkeleton label={t('search.searching')} />
    ) : null;
  } else if (query) {
    body = <CatalogResults q={query} onPlay={setPlaying} />;
  } else if (channel) {
    body = (
      <ChannelView
        key={channel.channel_id}
        channel={channel}
        managing={managing}
        onToast={setToast}
        onBack={() => {
          setChannel(null);
          setManaging(false);
        }}
        onPlay={setPlaying}
      />
    );
  } else {
    body = (
      <Home
        onPlay={setPlaying}
        onChannel={setChannel}
        onToast={setToast}
        managing={managing}
        sort={homeSort}
        tab={homeTab}
        onTab={setHomeTab}
        onSort={setHomeSort}
        includeShorts={me.include_shorts === true}
      />
    );
  }

  const left = youtube.data?.search.remaining_today ?? search?.remaining_today ?? 0;
  return (
    <>
      <Box
        component="form"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
        sx={{ mb: 2 }}
      >
        <Stack
          direction={{ xs: 'column', sm: 'row' }}
          spacing={1}
          sx={{ alignItems: { sm: 'center' } }}
        >
          {youtubeAllowed && (
            <ToggleButtonGroup
              size="small"
              exclusive
              value={mode}
              aria-label={t('search.where')}
              onChange={(_e, value: SearchMode | null) => {
                if (!value) return;
                // Results belong to the place searched: switching shows the
                // home page again, never a blank page or another search's
                // results (internal #463). The typed words stay.
                setMode(value);
                setQuery('');
                youtube.reset();
              }}
            >
              {SEARCH_MODES.map((value) => (
                <ToggleButton key={value} value={value}>
                  {t(`search.${value}`)}
                </ToggleButton>
              ))}
            </ToggleButtonGroup>
          )}
          <TextField
            size="small"
            label={t('search.label')}
            value={draft}
            onChange={(e) => {
              setDraft(e.target.value);
            }}
            slotProps={{ htmlInput: { maxLength: 100 } }}
            sx={{ flexGrow: 1 }}
          />
          <Button type="submit" variant="contained">
            {t('search.submit')}
          </Button>
          {query && !showRequests && <Button onClick={clear}>{t('search.back')}</Button>}
        </Stack>
        {youtubeAllowed && mode === 'youtube' && (
          <Chip size="small" sx={{ mt: 1 }} label={t('search.left', { count: left })} />
        )}
        {youtubeAllowed && mode === 'youtube' && today.length > 0 && (
          <Box component="section" aria-labelledby="watch-today-title" sx={{ mt: 1 }}>
            <Typography id="watch-today-title" variant="body2" color="text.secondary">
              {t('search.today')}
            </Typography>
            <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap', mt: 0.5 }}>
              {today.map((q) => (
                <Chip
                  key={q}
                  size="small"
                  variant="outlined"
                  label={q}
                  disabled={youtube.isPending}
                  onClick={() => {
                    again(q);
                  }}
                />
              ))}
            </Stack>
          </Box>
        )}
      </Box>
      <Stack
        direction="row"
        spacing={1}
        useFlexGap
        sx={{ justifyContent: 'flex-end', flexWrap: 'wrap', mb: 1 }}
      >
        <Button
          size="small"
          variant={showRequests ? 'contained' : 'outlined'}
          startIcon={<RequestsIcon />}
          aria-pressed={showRequests}
          onClick={() => {
            setManaging(false);
            setShowRequests(!showRequests);
          }}
        >
          {waiting > 0 ? t('requests.jump_waiting', { count: waiting }) : t('requests.title')}
        </Button>
        {(atHome || inChannel) && (
          <Button
            size="small"
            variant={managing ? 'contained' : 'outlined'}
            startIcon={managing ? <DoneIcon /> : <ManageIcon />}
            onClick={() => {
              setManaging(!managing);
            }}
          >
            {managing ? t('manage.done') : t('manage.open')}
          </Button>
        )}
      </Stack>
      {body}
      {playing && (
        <PlayerDialog
          video={playing}
          below={<VideoDescription videoId={playing.video_id} />}
          actions={<DescriptionButton videoId={playing.video_id} />}
          onClose={() => {
            const closed = playing.video_id;
            setPlaying(null);
            // Its tile carries where it was left: bring that one tile up to
            // date once the player's last report has had time to arrive.
            window.setTimeout(() => {
              void refreshLoadedVideo(queryClient, closed).catch(() => undefined);
            }, 1500);
          }}
        />
      )}
      <Snackbar
        open={toast !== null}
        autoHideDuration={5000}
        onClose={() => {
          setToast(null);
        }}
        message={toast ?? ''}
      />
    </>
  );
}

/** The home page's video lists: one is shown at a time, picked by a tab. */
type HomeTab = 'recent' | 'shorts' | 'approved' | 'favorites' | 'history';

interface HomeSection {
  id: HomeTab;
  title: string;
  videos: Video[];
  /** How many videos the list holds in all, when `videos` is only its start. */
  count?: number;
  /** The list loads a page at a time from the server. */
  paged?: HomeList;
}

function Home({
  onPlay,
  onChannel,
  onToast,
  managing,
  sort,
  onSort,
  tab,
  onTab,
  includeShorts,
}: {
  onPlay: (video: Video) => void;
  onChannel: (channel: Channel) => void;
  onToast: (text: string) => void;
  /** The "Manage" button (in the row above) is on. */
  managing: boolean;
  /** Order of the videos from all channels: newest or oldest first. */
  sort: 'newest' | 'oldest';
  onSort: (sort: 'newest' | 'oldest') => void;
  tab: HomeTab;
  onTab: (tab: HomeTab) => void;
  includeShorts: boolean;
}) {
  const { t } = useTranslation('watch');
  const catalog = useCatalogQuery(sort);
  useArrival(catalog.data, onChannel, onPlay);
  if (catalog.isPending) return <VideoGridSkeleton />;
  if (catalog.isError) return <Alert severity="error">{t('errors.generic')}</Alert>;
  const { channels, recent, shorts, approved_videos: approved, removed } = catalog.data;
  const live = catalog.data.live ?? [];
  const hasRemoved = removed.channels.length + removed.videos.length > 0;
  const nothing = !channels.length && !approved.length;
  if (managing) return <ManagePanel catalog={catalog.data} onToast={onToast} />;
  if (nothing && !hasRemoved) return <Alert severity="info">{t('home.empty')}</Alert>;
  // All videos, Shorts and one-off approvals each get a tab (owner request
  // 2026-10-03: stacked under each other, the later lists got lost). With
  // only one list there is nothing to switch between, so it keeps its title.
  // The first two can be thousands long, so they load a page at a time
  // (`paged`); the catalog only says how many there are.
  const counts = catalog.data.counts;
  const sections: HomeSection[] = [
    {
      id: 'recent' as const,
      title: t('home.recent'),
      videos: recent,
      count: counts?.recent ?? recent.length,
      paged: 'recent' as const,
    },
    {
      id: 'shorts' as const,
      title: t('home.shorts'),
      videos: includeShorts ? shorts : [],
      count: counts?.shorts ?? shorts.length,
      paged: 'shorts' as const,
    },
    { id: 'approved' as const, title: t('home.approved'), videos: sortByDate(approved, sort) },
    { id: 'favorites' as const, title: t('home.favorites'), videos: catalog.data.favorites ?? [] },
    // Most recently watched first, whatever the sort buttons say.
    { id: 'history' as const, title: t('home.history'), videos: catalog.data.history ?? [] },
  ].filter((section) => section.videos.length > 0);
  const shown = sections.find((section) => section.id === tab) ?? sections.at(0);
  return (
    <>
      {nothing && <Alert severity="info">{t('manage.all_removed')}</Alert>}
      {catalog.data.syncing && (
        <Alert severity="info" sx={{ mb: 2 }}>
          {t('home.syncing')}
        </Alert>
      )}
      {channels.length > 0 && (
        <Box component="section" sx={{ mb: 3 }}>
          <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
            {t('home.channels')}
          </Typography>
          <Stack direction="row" spacing={1} useFlexGap sx={{ flexWrap: 'wrap' }}>
            {channels.map((c) => (
              <Chip
                key={c.channel_id}
                label={c.title}
                onClick={() => {
                  onChannel(c);
                }}
              />
            ))}
          </Stack>
        </Box>
      )}
      {live.length > 0 && (
        <VideoGrid title={t('home.live')}>
          {live.map((v) => (
            <PlayableCard key={v.video_id} video={v} onPlay={onPlay} />
          ))}
        </VideoGrid>
      )}
      {recent.length + approved.length > 1 && (
        <div>
          <SortSelect
            value={sort}
            onChange={(next) => {
              if (next !== 'best') onSort(next);
            }}
          />
        </div>
      )}
      {sections.length > 1 && (
        <Tabs
          value={shown?.id}
          onChange={(_e, next: HomeTab) => {
            onTab(next);
          }}
          variant="scrollable"
          scrollButtons="auto"
          aria-label={t('home.lists')}
          sx={{ mb: 2, borderBottom: 1, borderColor: 'divider' }}
        >
          {sections.map((section) => (
            <Tab
              key={section.id}
              value={section.id}
              id={`watch-tab-${section.id}`}
              aria-controls="watch-tabpanel"
              label={t('home.tab', {
                title: section.title,
                count: section.count ?? section.videos.length,
              })}
            />
          ))}
        </Tabs>
      )}
      {shown && (
        <div
          id="watch-tabpanel"
          role={sections.length > 1 ? 'tabpanel' : undefined}
          aria-labelledby={sections.length > 1 ? `watch-tab-${shown.id}` : undefined}
        >
          {shown.paged ? (
            <>
              {sections.length === 1 && (
                <Typography variant="h6" component="h2" sx={{ mb: 1 }}>
                  {shown.title}
                </Typography>
              )}
              <HomeVideos list={shown.paged} sort={sort} onPlay={onPlay} />
            </>
          ) : (
            <VideoGrid title={sections.length > 1 ? undefined : shown.title}>
              {shown.videos.map((v) => (
                <PlayableCard key={v.video_id} video={v} onPlay={onPlay} />
              ))}
            </VideoGrid>
          )}
        </div>
      )}
    </>
  );
}

/** One of the home page's long lists, loading more as the viewer scrolls. */
function HomeVideos({
  list,
  sort,
  onPlay,
}: {
  list: HomeList;
  sort: DateSort;
  onPlay: (video: Video) => void;
}) {
  const query = useHomeVideosQuery(list, sort, true);

  return (
    <PagedVideos
      query={query}
      empty={null}
      renderCard={(v) => <PlayableCard key={v.video_id} video={v} onPlay={onPlay} />}
    />
  );
}

function ChannelView({
  channel,
  onBack,
  onPlay,
  managing,
  onToast,
}: {
  channel: Channel;
  onBack: () => void;
  onPlay: (v: Video) => void;
  /** "Manage" is on: tiles offer "Hide" instead of playing. */
  managing: boolean;
  onToast: (text: string) => void;
}) {
  const { t } = useTranslation('watch');
  const serverText = useWatchServerText();
  const queryClient = useQueryClient();
  const hide = useMutation<Notice, ApiError, string>({
    mutationFn: (videoId) => watchActions.remove({ kind: 'video', target_id: videoId }),
    onSuccess: async (notice, videoId) => {
      onToast(serverText(notice));
      await changeLoadedVideo(queryClient, videoId, () => null);
    },
    onError: (error) => {
      onToast(serverText(error));
    },
  });
  const [sort, setSort] = useState<DateSort>('newest');
  const [tab, setTab] = useState<ChannelTab>('videos');
  const summary = useChannelSummaryQuery(channel.channel_id, sort);
  // Videos, Shorts and favorites each get a tab, as on the home page; a
  // list with nothing in it has none. Until the counts arrive, Videos.
  const counts = summary.data?.counts;
  const favorites = summary.data?.favorites ?? [];
  const tabs = counts
    ? CHANNEL_TABS.filter((id) => (id === 'favorites' ? favorites.length : counts[id]) > 0)
    : [];
  const shown = tabs.includes(tab) ? tab : (tabs.at(0) ?? 'videos');
  const query = useChannelQuery(channel.channel_id, shown === 'shorts' ? 'shorts' : 'videos', sort);
  const details = query.data?.pages.at(0)?.channel;
  const live = query.data?.pages.at(0)?.live ?? [];
  const tabTitle = (id: ChannelTab) => (id === 'videos' ? t('channel.videos') : t(`home.${id}`));
  const renderCard = (v: Video) =>
    managing ? (
      <VideoCard
        key={v.video_id}
        video={v}
        actions={
          <Button
            size="small"
            color="error"
            disabled={hide.isPending}
            aria-label={t('manage.hide_named', { title: v.title })}
            onClick={() => {
              hide.mutate(v.video_id);
            }}
          >
            {t('manage.hide')}
          </Button>
        }
      />
    ) : (
      <PlayableCard key={v.video_id} video={v} onPlay={onPlay} />
    );

  return (
    <>
      <Button onClick={onBack} sx={{ mb: 1 }}>
        {t('channel.back')}
      </Button>
      <ChannelHeader
        title={details?.title ?? channel.title}
        icon={details?.thumbnail_url ?? channel.thumbnail_url}
        banner={details?.banner_url ?? null}
      />
      <div>
        <SortSelect
          value={sort}
          onChange={(next) => {
            if (next !== 'best') setSort(next);
          }}
        />
      </div>
      {managing && (
        <Typography color="text.secondary" sx={{ mb: 2 }}>
          {t('manage.channel_hint')}
        </Typography>
      )}
      {!managing && details?.live_off && (
        <LiveStreamsNote
          channelId={channel.channel_id}
          asked={details.live_requested === true}
          onToast={onToast}
        />
      )}
      {!managing && live.length > 0 && (
        <VideoGrid title={t('channel.live')}>
          {live.map((v) => (
            <PlayableCard key={v.video_id} video={v} onPlay={onPlay} />
          ))}
        </VideoGrid>
      )}
      {tabs.length > 1 && (
        <Tabs
          value={shown}
          onChange={(_e, next: ChannelTab) => {
            setTab(next);
          }}
          variant="scrollable"
          scrollButtons="auto"
          aria-label={t('channel.lists')}
          sx={{ mb: 2, borderBottom: 1, borderColor: 'divider' }}
        >
          {tabs.map((id) => (
            <Tab
              key={id}
              value={id}
              id={`watch-channel-tab-${id}`}
              aria-controls="watch-channel-tabpanel"
              label={t('home.tab', {
                title: tabTitle(id),
                count: id === 'favorites' ? favorites.length : counts?.[id],
              })}
            />
          ))}
        </Tabs>
      )}
      <div
        id="watch-channel-tabpanel"
        role={tabs.length > 1 ? 'tabpanel' : undefined}
        aria-labelledby={tabs.length > 1 ? `watch-channel-tab-${shown}` : undefined}
      >
        {shown === 'favorites' ? (
          <VideoGrid>{favorites.map(renderCard)}</VideoGrid>
        ) : (
          <PagedVideos
            query={query}
            loadingLabel={t('channel.loading', { title: channel.title })}
            empty={
              <Alert severity="info">
                {details?.synced ? t('channel.empty') : t('channel.not_synced')}
              </Alert>
            }
            renderCard={renderCard}
          />
        )}
      </div>
    </>
  );
}

/** A channel page's lists, in tab order. */
type ChannelTab = ChannelList | 'favorites';
const CHANNEL_TABS: readonly ChannelTab[] = ['videos', 'shorts', 'favorites'];

// YouTube's own size-and-crop suffix for a wide banner.
const BANNER_CROP = '=w1707-fcrop64=1,00005a57ffffa5a8-k-c0xffffffff-no-nd-rj';

/** The top of a channel's page: its banner and icon from YouTube (GH
 *  #156), so the page looks like the channel. Both are decoration: the
 *  name is the heading. */
function ChannelHeader({
  title,
  icon,
  banner,
}: {
  title: string;
  icon: string | null;
  banner: string | null;
}) {
  return (
    <Box component="header" sx={{ mb: 2 }}>
      {banner && (
        <Box
          component="img"
          src={banner + BANNER_CROP}
          alt=""
          data-testid="watch-channel-banner"
          sx={{
            display: 'block',
            width: '100%',
            aspectRatio: '6.2 / 1',
            objectFit: 'cover',
            borderRadius: 2,
            mb: 1.5,
          }}
        />
      )}
      <Stack direction="row" spacing={1.5} sx={{ alignItems: 'center' }}>
        {icon && <Avatar src={icon} alt="" sx={{ width: 56, height: 56 }} />}
        <Typography variant="h5" component="h2">
          {title}
        </Typography>
      </Stack>
    </Box>
  );
}

function CatalogResults({ q, onPlay }: { q: string; onPlay: (v: Video) => void }) {
  const { t } = useTranslation('watch');
  const [sort, setSort] = useState<DateSort>('newest');
  const results = useCatalogSearchQuery(q, sort);

  return (
    <>
      <SortSelect
        value={sort}
        onChange={(next) => {
          if (next !== 'best') setSort(next);
        }}
      />
      <PagedVideos
        query={results}
        loadingLabel={t('search.searching')}
        empty={<Alert severity="info">{t('search.no_results')}</Alert>}
        renderCard={(v) => <PlayableCard key={v.video_id} video={v} onPlay={onPlay} />}
      />
    </>
  );
}
